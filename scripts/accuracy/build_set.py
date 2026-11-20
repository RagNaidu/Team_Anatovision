"""build-set: the golden set. (1) the anchor template, (2) the hand-written adversarial items, (3) the synthetic items (REAL gateway calls, about 170), (4) the review CSV."""
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts.accuracy import anchors, hand_written, store, synth
from scripts.accuracy.splits import stratified_split

REVIEW_COLUMNS = ["id", "question", "reference_answer", "key_points", "source_passage_reference", "source_passage_text",
                  "reasonable_student_question (Y/N)", "reference_answer_correct (Y/N/edit)", "edited_reference_answer", "comments"]


def write_static():
    """Anchor template + hand-written items (no gateway call)."""
    g = store.golden_dir()
    g.mkdir(parents=True, exist_ok=True)
    tpl = g / "anchors_template.csv"
    if not tpl.exists():
        anchors.write_template(tpl)
    hand = hand_written.build()
    assign_hand_splits(hand, {r["id"]: r["split"] for r in store.read_jsonl(g / "hand_written.jsonl") if r.get("split")})
    store.write_jsonl(g / "hand_written.jsonl", hand)
    return len(hand)


def assign_hand_splits(items, existing):
    """Items already in the file keep their split (a result may already exist for them). New items are handed out inside their category so that the side with
    FEWER items of that category gets the next one (ties broken by a hash), which keeps every category as even as it can be. Mutates `items`."""
    from scripts.accuracy.splits import split_of
    count = {}
    for it in items:
        if it["id"] in existing:
            it["split"] = existing[it["id"]]
            count.setdefault(it["category"], {"dev": 0, "test": 0})[it["split"]] += 1
    for it in sorted((i for i in items if i["id"] not in existing), key=lambda i: i["id"]):
        c = count.setdefault(it["category"], {"dev": 0, "test": 0})
        side = "dev" if c["dev"] < c["test"] else "test" if c["test"] < c["dev"] else split_of(it["id"])
        it["split"] = side
        c[side] += 1
    return items


def save_prompt():
    p = store.EVAL / "prompts" / "synthetic_generation.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"version {synth.GEN_VERSION}\nmodel: {synth.GEN_MODEL_DEFAULT} (env {synth.GEN_MODEL_ENV})\n\nSYSTEM PROMPT (the style line is filled from this table):\n"
                 + synth.PROMPT + "\n\nSTYLE LINES:\n" + "\n".join(f"- {k}: {v}" for k, v in synth.TYPE_HINT.items())
                 + "\n\nUSER MESSAGE: 'LECTURE: <lecture title>\\nSECTION: <breadcrumb>\\nPASSAGE:\\n<chunk text>'\n", encoding="utf-8")


def generate(chunks, client, guard, workers=4, log=print, n_notes=synth.N_NOTES, n_guide=synth.N_GUIDE):
    """Generate for the selected passages until the targets are met. Every attempt is appended to golden/synthetic_raw.jsonl (resume = skip the chunk ids done)."""
    import os
    from src import llm
    model = os.environ.get(synth.GEN_MODEL_ENV) or synth.GEN_MODEL_DEFAULT
    raw_path = store.golden_dir() / "synthetic_raw.jsonl"
    cands = synth.select_candidates(chunks, n_notes, n_guide)
    order = {c["id"]: n for n, c in enumerate(cands)}
    attempted = {r["chunk_id"]: r for r in store.read_jsonl(raw_path)}
    need = {"notes": n_notes, "dissection_guide": n_guide}

    def accepted(st):
        return sum(1 for r in attempted.values() if r["ok"] and r["source_type"] == st)

    def one(arg):
        n, c = arg
        qtype = "procedure" if c["source_type"] == "dissection_guide" else synth.TYPES[n % len(synth.TYPES)]
        system = synth.PROMPT.format(hint=synth.TYPE_HINT[qtype])
        user = f"LECTURE: {c['lecture']}\nSECTION: {c['breadcrumb']}\nPASSAGE:\n{c['text']}"
        try:
            gen, _ = llm.complete_json(client, system, [{"role": "user", "content": user}], synth.MAX_TOKENS, synth.SCHEMA, model)
            ok, why = synth.check_generated(gen, c)
        except Exception as exc:
            if guard.exhausted:
                return
            gen, ok, why = {}, False, f"generation error: {type(exc).__name__}"
        row = {"chunk_id": c["id"], "order": order[c["id"]], "source_type": c["source_type"], "qtype": qtype, "ok": ok, "reason": why, "gen": gen}
        store.append_jsonl(raw_path, row)
        attempted[c["id"]] = row

    batch_size = 24
    while True:
        todo = [(n, c) for n, c in enumerate(cands) if c["id"] not in attempted and accepted(c["source_type"]) < need[c["source_type"]]]
        # only as many as still needed per type (a little extra, since some are filtered): never the whole candidate list at once
        picked, per = [], {"notes": 0, "dissection_guide": 0}
        for n, c in todo:
            st = c["source_type"]
            if per[st] < max(0, need[st] - accepted(st)) + 2 and len(picked) < batch_size:
                picked.append((n, c))
                per[st] += 1
        if not picked or guard.remaining() < 20:
            break
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(one, picked))
        log(f"synthetic: accepted notes {accepted('notes')}/{need['notes']}, guide {accepted('dissection_guide')}/{need['dissection_guide']}; calls {guard.total()}/{guard.cap}")
        if guard.exhausted:
            break
    return attempted


def finalize(chunks, attempted, n_notes=synth.N_NOTES, n_guide=synth.N_GUIDE):
    """Accepted generations -> golden/synthetic.jsonl (ids in candidate order, stratified split) and the review CSV for Dr. Inglis."""
    by_id = {c["id"]: c for c in chunks}
    ok = sorted((r for r in attempted.values() if r["ok"]), key=lambda r: r["order"])
    keep, count = [], {"notes": 0, "dissection_guide": 0}
    for r in ok:
        lim = n_notes if r["source_type"] == "notes" else n_guide
        if count[r["source_type"]] < lim:
            keep.append(r)
            count[r["source_type"]] += 1
    items = [synth.make_item(n, by_id[r["chunk_id"]], r["gen"], r["qtype"]) for n, r in enumerate(keep, start=1)]
    split = stratified_split(items, lambda it: (it["category"], it["lecture"]))
    for it in items:
        it["split"] = split[it["id"]]
    store.write_jsonl(store.golden_dir() / "synthetic.jsonl", items)
    write_review_csv(items, by_id)
    reasons = {}
    for r in attempted.values():
        if not r["ok"]:
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
    return items, {"attempts": len(attempted), "accepted": len(ok), "kept": len(items), "rejected_by_reason": reasons}


def write_review_csv(items, by_id, path=None):
    p = Path(path or store.for_inglis() / "review_synthetic.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(REVIEW_COLUMNS)
        for it in items:
            c = by_id.get(it["source_chunk_id"], {})
            w.writerow([it["id"], it["question"], it["reference"], " | ".join(it["key_points"]), f"{it['breadcrumb']} [{it['source_chunk_id']}]", c.get("text", ""), "", "", "", ""])
    return p


def read_review(path=None):
    """Dr. Inglis's review of the synthetic items -> {"reviewed": n, "rejected": {ids}, "edited": {id: text}}. An item is rejected when 'reasonable student question' = N or
    'reference answer correct' = N. A missing or empty file means nothing is reviewed yet (the report then says so and gives only the 'all items' numbers)."""
    p = Path(path or store.for_inglis() / "review_synthetic.csv")
    out = {"reviewed": 0, "rejected": set(), "edited": {}}
    if not p.exists():
        return out
    with p.open(newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            q = (r.get("reasonable_student_question (Y/N)") or "").strip().lower()
            a = (r.get("reference_answer_correct (Y/N/edit)") or "").strip().lower()
            if not q and not a:
                continue
            out["reviewed"] += 1
            if q.startswith("n") or a == "n":
                out["rejected"].add(r["id"])
            elif a == "edit" and (r.get("edited_reference_answer") or "").strip():
                out["edited"][r["id"]] = r["edited_reference_answer"].strip()
    return out
