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
    r.add_argument("--workers", type=int, default=4)
    r.add_argument("--cap", type=int, default=0)
    r.set_defaults(fn=cmd_run)
    b = sub.add_parser("build-set", help="golden set: template, hand-written items, synthetic items (REAL gateway calls)")
    b.add_argument("--skip-synthetic", action="store_true")
    b.add_argument("--workers", type=int, default=4)
    b.add_argument("--cap", type=int, default=0)
    b.set_defaults(fn=cmd_build_set)
    i = sub.add_parser("import-anchors", help="merge Dr. Inglis's anchor CSV into the golden set")
    i.add_argument("csv")
    i.set_defaults(fn=cmd_import_anchors)
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
