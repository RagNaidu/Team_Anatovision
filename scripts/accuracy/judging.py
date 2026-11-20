"""Which judge calls each end-to-end record needs, and running them (resumable, counted against the budget)."""
from concurrent.futures import ThreadPoolExecutor

from scripts.accuracy import judge, scoring, store


def kinds_needed(item, rec):
    """The judge kinds a record needs. Refused answers need none (a refusal has no claims to check)."""
    if scoring.refused(rec):
        return []
    cat = item.get("category") or "answerable"
    if cat == "answerable":
        return ["reference", "support"] if rec["rep"] == 0 else ["reference"]
    if rec["rep"] > 0:
        return []
    return ["support"] + (["premise"] if cat == "wrong_premise" else [])


def tasks(items_by_id, records, done):
    out = []
    for rec in records:
        it = items_by_id.get(rec["id"])
        if not it:
            continue
        for kind in kinds_needed(it, rec):
            if kind == "reference" and not it.get("key_points"):
                continue
            if (rec["id"], rec["rep"], kind) not in done:
                out.append((it, rec, kind))
    return out


def run(client, guard, items_by_id, records, path, workers=4, log=print, complete_json=None):
    done = store.done_keys(path, lambda r: (r["id"], r["rep"], r["kind"]))
    todo = tasks(items_by_id, records, done)
    stats = {"done": 0, "stopped": ""}

    def work(t):
        it, rec, kind = t
        if guard.exhausted or guard.remaining() < 2:
            stats["stopped"] = "call budget reached"
            return
        res = judge.call(client, kind, it, rec, complete_json)
        if guard.exhausted:
            stats["stopped"] = "call budget reached"
            return
        store.append_jsonl(path, {"id": it["id"], "rep": rec["rep"], "kind": kind, "split": rec.get("split"), "model": judge.judge_model(), "version": judge.JUDGE_VERSION, "result": res})
        stats["done"] += 1
        if stats["done"] % 10 == 0:
            log(f"judged {stats['done']}/{len(todo)}; calls {guard.total()}/{guard.cap}")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        list(ex.map(work, todo))
    return stats
