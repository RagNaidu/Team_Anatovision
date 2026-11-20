"""python -m scripts.accuracy <subcommand>. See docs/ACCURACY_NEXT.md. Subcommands that call the gateway: build-set (synthetic part), run, judge."""
import argparse
import json
import os
import sys
from pathlib import Path

from scripts.accuracy import store

SANDBOX_DIR = Path(os.environ.get("ACCURACY_SANDBOX") or Path.home() / "anatovision_eval_sandbox")
STAMP_KEYS = ("answer_model", "grader_model", "answer_prompt_version", "grader_prompt_version", "min_cosine", "top_k", "grader_mode", "index_chunks_sha256",
              "answer_cache", "grader_cache_days", "helper_cache_seconds", "web_fallback", "rerank")


def open_box(cap=None, label=""):
    """The sandbox (copied data, redirected paths) + the call guard installed on the gateway. -> (box, guard)."""
    from scripts.accuracy import budget, sandbox
    box = sandbox.enter(SANDBOX_DIR)
    guard = budget.Guard(store.EVAL / "budget.db", cap or budget.DEFAULT_CAP)
    guard.label = label
    budget.install(guard)
    return box, guard


def stamp_for(run_dir, extra=None):
    """Write the config stamp of a run on its first start; on a resume refuse to continue under a different configuration."""
    from scripts.accuracy import sandbox
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    now = sandbox.config_stamp(extra)
    path = run_dir / "config.json"
    if path.exists():
        old = json.loads(path.read_text())
        diff = {k: (old.get(k), now.get(k)) for k in STAMP_KEYS if old.get(k) != now.get(k)}
        if diff:
            sys.exit(f"refusing to resume {run_dir.name}: the configuration changed {diff}. Use a new --run-id.")
        return old
    path.write_text(json.dumps(now, indent=2))
    return now


def cmd_run(a):
    from scripts.accuracy import items as its, run as runner
    box, guard = open_box(a.cap, f"run:{a.run_id}")
    run_dir = store.runs_dir() / a.run_id
    stamp_for(run_dir, {"split_run": a.split, "run_id": a.run_id})
    rt = box.runtime()
    items = its.load(a.sources.split(","), None if a.split == "all" else a.split)
    if a.ids:
        want = set(a.ids.split(","))
        items = [i for i in items if i["id"] in want]
    if a.stability:
        from scripts.accuracy import stability
        items = stability.select(its.load(["synthetic", "anchor"], "dev"), a.stability)
        a.reps = max(a.reps, 3)
    if a.limit:
        items = items[:a.limit]
    print(f"{len(items)} items; calls so far {guard.total()}/{guard.cap}", flush=True)
    for rep in range(a.reps):
        st = runner.run_items(rt, items, run_dir, guard, rep=rep, workers=a.workers)
        print(f"rep {rep}: {st}", flush=True)
        if st["stopped"]:
            break
    print(f"calls used in total: {guard.total()}/{guard.cap}")


def cmd_build_set(a):
    from scripts.accuracy import build_set, items as its
    n_hand = build_set.write_static()
    build_set.save_prompt()
    print(f"hand-written items: {n_hand}; anchor template: {store.golden_dir() / 'anchors_template.csv'}", flush=True)
    if a.skip_synthetic:
        return
    box, guard = open_box(a.cap, "build-set")
    from src import llm
    from src.retrieval import index
    chunks = store.read_jsonl(index.CHUNKS_PATH)
    client = llm.make_client()
    attempted = build_set.generate(chunks, client, guard, workers=a.workers)
    items, summary = build_set.finalize(chunks, attempted)
    print(json.dumps(summary, indent=1))
    print(f"synthetic items: {len(items)}; calls used in total {guard.total()}/{guard.cap}")


def cmd_retrieval(a):
    """Stage-by-stage rank of the source passage of every synthetic item (local: no gateway call). Written to runs/<run-id>/retrieval.jsonl."""
    from scripts.accuracy import items as its, retrieval
    global SANDBOX_DIR
    SANDBOX_DIR = Path(str(SANDBOX_DIR) + "_retrieval")          # its own copy: this can run while a gateway run uses the other one
    box, guard = open_box(a.cap, "retrieval")
    rt = box.runtime()
    path = store.runs_dir() / a.run_id / "retrieval.jsonl"
    done = store.done_keys(path, lambda r: r["id"])
    n = 0
    for it in its.load(["synthetic"]):
        if it["id"] in done:
            continue
        r = retrieval.stage_ranks(rt.searcher, it)
        store.append_jsonl(path, {"id": it["id"], **r})
        n += 1
    print(f"retrieval stages computed for {n} items -> {path}")


def load_run(run_id, split):
    recs = store.read_jsonl(store.runs_dir() / run_id / "results.jsonl")
    return [r for r in recs if split == "all" or r.get("split") == split]


def cmd_judge(a):
    """Reference / support / premise judge calls for the records of a run (REAL gateway calls, counted)."""
    from scripts.accuracy import items as its, judge, judging
    box, guard = open_box(a.cap, f"judge:{a.run_id}")
    from src import llm
    judge.save_prompts()
    items = {i["id"]: i for i in its.load()}
    recs = load_run(a.run_id, a.split)
    st = judging.run(llm.make_client(), guard, items, recs, store.runs_dir() / a.run_id / "judge.jsonl", workers=a.workers)
    print(f"judge: {st}; calls used in total {guard.total()}/{guard.cap}")


def cmd_score(a):
    """Leaks and per-category verdicts of the records (local, no gateway call) -> runs/<run>/scores.jsonl."""
    from scripts.accuracy import items as its, scores
    global SANDBOX_DIR
    SANDBOX_DIR = Path(str(SANDBOX_DIR) + "_retrieval")
    box, guard = open_box(a.cap, "score")
    items = {i["id"]: i for i in its.load()}
    d = store.runs_dir() / a.run_id
    rows, n_bank = scores.run(items, store.read_jsonl(d / "results.jsonl"), store.read_jsonl(d / "judge.jsonl"), box.tmp / "data" / "question_bank" / "bank.db")
    store.write_jsonl(d / "scores.jsonl", rows)
    print(f"scored {len(rows)} records ({n_bank} question-bank texts checked for leaks) -> {d / 'scores.jsonl'}")


def cmd_sweep(a):
    """Gate inputs of every item (local, no gateway call) -> runs/<run>/gate.jsonl, and the MIN_COSINE table."""
    from scripts.accuracy import items as its, report, sweep
    global SANDBOX_DIR
    SANDBOX_DIR = Path(str(SANDBOX_DIR) + "_retrieval")
    box, guard = open_box(a.cap, "sweep")
    rt = box.runtime()
    path = store.runs_dir() / a.run_id / "gate.jsonl"
    done = store.done_keys(path, lambda r: r["id"])
    for it in its.load():
        if it["id"] in done or sweep.role(it) is None:
            continue
        store.append_jsonl(path, {"id": it["id"], "split": it["split"], "category": it.get("category"), "role": sweep.role(it), **sweep.gate_inputs(rt.searcher, it)})
    print(report.md_gate(report.gate_tables(store.read_jsonl(path))))


def cmd_label_sheet(a):
    """60 DEV answers for human labels, blind to the grader (+ the 30-answer correctness sample). Sheets for Dr. Inglis and for teammates; the key stays under runs/."""
    import shutil
    from scripts.accuracy import items as its, label_sheet
    items = {i["id"]: i for i in its.load()}
    recs = [r for r in store.read_jsonl(store.runs_dir() / a.run_id / "results.jsonl") if r.get("split") == "dev"]
    rows, key, avail = label_sheet.build(recs, items)
    d = store.runs_dir() / a.run_id
    store.write_jsonl(d / "label_key.jsonl", key)
    p = label_sheet.write_sheet(rows, store.for_inglis() / "grader_label_sheet.csv")
    q = store.for_teammates() / "grader_label_sheet_teammates.csv"
    q.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(p, q)
    cs = label_sheet.correctness_sample(recs, items)
    import csv
    with (store.for_inglis() / "review_correctness_sample.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["review_id", "question", "reference_answer", "key_points", "answer (as shown to a student)", "answer_correct (Y/N/partial)", "comments"])
        for c in cs:
            w.writerow([c["review_id"], c["question"], c["reference_answer"], c["key_points"], c["answer"], "", ""])
    store.write_jsonl(d / "correctness_key.jsonl", [{"review_id": c["review_id"], "id": c["id"]} for c in cs])
    shutil.copy2(store.for_inglis() / "review_correctness_sample.csv", store.for_teammates() / "review_correctness_sample_teammates.csv")
    print(f"label sheet: {len(rows)} answers (grader verdicts available in DEV: {avail}) -> {p}\nteammate copy -> {q}\ncorrectness sample: {len(cs)}")


def cmd_import_labels(a):
    from scripts.accuracy import label_sheet
    labels = label_sheet.read_sheet(a.csv)
    out = store.runs_dir() / a.run_id / f"labels_{a.rater}.jsonl"
    store.write_jsonl(out, labels)
    print(f"{len(labels)} labels from {a.rater} -> {out}")


def cmd_kappa(a):
    from scripts.accuracy import label_sheet
    d = store.runs_dir() / a.run_id
    key = store.read_jsonl(d / "label_key.jsonl")
    files = sorted(d.glob("labels_*.jsonl"))
    if not files:
        recs = [r for r in store.read_jsonl(d / "results.jsonl") if r.get("split") == "dev"]
        print("Labels needed: no labels_*.jsonl yet. Grader distribution only:", label_sheet.grader_distribution(recs))
        return
    for f in files:
        rep = label_sheet.agreement(store.read_jsonl(f), key)
        print(f.name, json.dumps(rep, default=str, indent=1))
    if len(files) >= 2:
        print("inter-rater:", label_sheet.two_raters(store.read_jsonl(files[0]), store.read_jsonl(files[1])))


def load_for_report(run_id):
    from scripts.accuracy import items as its, build_set, label_sheet
    d = store.runs_dir() / run_id
    items = {i["id"]: i for i in its.load()}
    labels = [l for f in sorted(d.glob("labels_*.jsonl")) for l in store.read_jsonl(f)][:0]
    files = sorted(d.glob("labels_*.jsonl"), key=lambda f: (0 if "inglis" in f.name else 1, f.name))      # Dr. Inglis's labels first
    kappa = label_sheet.agreement(store.read_jsonl(files[0]), store.read_jsonl(d / "label_key.jsonl")) if files else {"n": 0}
    budget_rows = {}
    try:
        from scripts import accuracy as _a      # noqa: F401
        import sqlite3
        con = sqlite3.connect(store.EVAL / "budget.db")
        budget_rows = dict(con.execute("SELECT label, n FROM calls").fetchall())
        con.close()
    except Exception:
        pass
    cfg = json.loads((d / "config.json").read_text()) if (d / "config.json").exists() else {}
    return (items, store.read_jsonl(d / "results.jsonl"), store.read_jsonl(d / "judge.jsonl"), store.read_jsonl(d / "retrieval.jsonl"), store.read_jsonl(d / "gate.jsonl"),
            store.read_jsonl(d / "scores.jsonl"), kappa, build_set.read_review(), cfg, budget_rows)


def cmd_report(a):
    from scripts.accuracy import report
    items, recs, jr, st, gt, sc, kappa, review, cfg, budget_rows = load_for_report(a.run_id)
    keep = ("git_sha", "index_version", "index_chunks", "answer_model", "rewrite_model", "grader_model", "answer_prompt_version", "grader_prompt_version", "min_cosine", "top_k", "grader_mode", "rerank",
            "answer_cache", "grader_cache_days", "helper_cache_seconds", "gateway_max_inflight", "web_fallback", "date")
    total = sum(budget_rows.values())
    budget = {"gateway calls used (all subcommands, every attempt counted)": f"{total} of the hard cap {2000} (expected about 1,300)", **{f"calls by step `{k}`": v for k, v in sorted(budget_rows.items())}}
    chunks = store.read_jsonl(Path(SANDBOX_DIR) / "data" / "index" / "chunks.jsonl") or store.read_jsonl(store.ROOT / "data" / "index" / "chunks.jsonl")
    sections = {c["id"]: c.get("section_id") for c in chunks}
    m = report.compute(items, recs, jr, st, gt, sc, kappa, review, budget=budget, config={k: cfg.get(k) for k in keep if k in cfg}, section_of=sections.get)
    ds = store.EVAL / "data_safety.txt"
    text = report.render(m, items, data_safety=ds.read_text(encoding="utf-8").strip() if ds.exists() else "")
    Path(a.out).write_text(text, encoding="utf-8")
    print(f"report -> {a.out} ({len(text)} characters)")


def cmd_import_anchors(a):
    from scripts.accuracy import anchors
    added, total, problems = anchors.import_csv(a.csv)
    print(f"anchors: {added} added, {total} in total")
    for p in problems:
        print("  problem:", p)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scripts.accuracy")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="end-to-end run (REAL gateway calls, counted against the cap)")
    r.add_argument("--run-id", required=True)
    r.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    r.add_argument("--sources", default="synthetic,hand,anchor")
    r.add_argument("--ids", default="")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--stability", type=int, default=0, help="N answerable DEV items, each run 3 times (reps 0-2)")
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--cap", type=int, default=0)
    r.set_defaults(fn=cmd_run)
    b = sub.add_parser("build-set", help="golden set: template, hand-written items, synthetic items (REAL gateway calls)")
    b.add_argument("--skip-synthetic", action="store_true")
    b.add_argument("--workers", type=int, default=4)
    b.add_argument("--cap", type=int, default=0)
    b.set_defaults(fn=cmd_build_set)
    j = sub.add_parser("judge", help="judge calls for a run's records (REAL gateway calls, counted)")
    j.add_argument("--run-id", default="main")
    j.add_argument("--split", choices=("dev", "test", "all"), default="dev")
    j.add_argument("--workers", type=int, default=4)
    j.add_argument("--cap", type=int, default=0)
    j.set_defaults(fn=cmd_judge)
    sc = sub.add_parser("score", help="leaks and per-category verdicts (no gateway call)")
    sc.add_argument("--run-id", default="main")
    sc.add_argument("--cap", type=int, default=0)
    sc.set_defaults(fn=cmd_score)
    sw = sub.add_parser("sweep", help="MIN_COSINE sweep (no gateway call)")
    sw.add_argument("--run-id", default="main")
    sw.add_argument("--cap", type=int, default=0)
    sw.set_defaults(fn=cmd_sweep)
    ls = sub.add_parser("label-sheet", help="blind label sheets for humans (no gateway call)")
    ls.add_argument("--run-id", default="main")
    ls.set_defaults(fn=cmd_label_sheet)
    il = sub.add_parser("import-labels", help="read a filled label sheet")
    il.add_argument("csv")
    il.add_argument("--rater", required=True)
    il.add_argument("--run-id", default="main")
    il.set_defaults(fn=cmd_import_labels)
    kp = sub.add_parser("kappa", help="grader vs human agreement")
    kp.add_argument("--run-id", default="main")
    kp.set_defaults(fn=cmd_kappa)
    rp = sub.add_parser("report", help="render docs/ACCURACY.md from the numbers (numbers and ids only)")
    rp.add_argument("--run-id", default="main")
    rp.add_argument("--out", default=str(store.ROOT / "docs" / "ACCURACY.md"))
    rp.set_defaults(fn=cmd_report)
    t = sub.add_parser("retrieval", help="rank of the source passage at each retrieval stage (no gateway call)")
    t.add_argument("--run-id", default="main")
    t.add_argument("--cap", type=int, default=0)
    t.set_defaults(fn=cmd_retrieval)
    i = sub.add_parser("import-anchors", help="merge Dr. Inglis's anchor CSV into the golden set")
    i.add_argument("csv")
    i.set_defaults(fn=cmd_import_anchors)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
