"""End-to-end run: every item goes through the SAME path production uses (service.ask: search, rerank, answer, citation check, the grader, the one rewrite).

Each item's record is appended to results.jsonl the moment it finishes (resume = skip the (id, rep) pairs already there). The call budget (budget.Guard) is enforced
on every gateway request; an item that finished after the budget ran out is NOT recorded, so a resume runs it again.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from scripts.accuracy import store

RESERVE = 10                    # an item is not started with fewer calls than this left (an item normally takes 3 to 6)
KEEP_EVENTS = ("search", "threshold", "grader_check", "grader_regen", "followup", "topic_check", "access_check", "citation_check", "term_check", "web_lookup",
               "coverage_check", "error", "procedural_question", "list_question", "explain_question")


class StopRun(Exception):
    pass


def compact_events(events):
    out = []
    for e in events:
        if e.get("kind") in KEEP_EVENTS:
            d = dict(e.get("detail") or {})
            out.append({"kind": e["kind"], "t": e.get("t"), "detail": d})
    return out


def record_of(item, rep, res, seconds, calls):
    """The stored result of one run of one item (note text allowed: this file lives under eval/accuracy/ only)."""
    chunks = res.get("retrieved_chunks") or []
    cites = [{"n": c.get("n"), "cite": c.get("cite"), "matched": bool(c.get("matched")), "chunk": c.get("chunk"),
              "chunk_id": (chunks[c["chunk"]]["id"] if c.get("chunk") is not None and c["chunk"] < len(chunks) else None)} for c in res.get("citations") or []]
    events = compact_events(res.get("events") or [])
    regen = [e for e in events if e["kind"] == "grader_regen"]
    thr = next((e for e in events if e["kind"] == "threshold"), None)
    sea = next((e for e in events if e["kind"] == "search"), None)
    grade = res.get("grade", "off")
    return {"id": item["id"], "rep": rep, "split": item.get("split"), "category": item.get("category", "answerable"), "question": item["question"],
            "status": res.get("status"), "reason": res.get("reason"), "mode": res.get("mode"), "tier": res.get("tier"), "basis": res.get("basis"),
            "answer": res.get("answer_text", ""), "citations": cites, "n_unmatched": res.get("n_unmatched"),
            "retrieved": [{"id": c.get("id"), "lecture": c.get("lecture"), "source_type": c.get("source_type"), "cosine": c.get("cosine"), "score": c.get("score"),
                           "cite": c.get("cite"), "text": c.get("text")} for c in chunks],
            "best_cosine": (thr or {}).get("detail", {}).get("best_cosine"), "found": (thr or {}).get("detail", {}).get("found"),
            "rerank_note": (sea or {}).get("detail", {}).get("rerank_note"), "reranked": (sea or {}).get("detail", {}).get("reranked"),
            "grade": grade, "grade_note": res.get("grade_note"), "grader": res.get("grader") or [], "grade_meta": res.get("grade_meta"),
            "rewritten": any(e["detail"].get("rewritten") for e in regen), "regens": (res.get("grade_meta") or {}).get("regens", 0),
            "unverified": grade == "unverified", "refused": res.get("status") != "answered", "access_limited": bool(res.get("access_limited")),
            "seconds": round(seconds, 2), "calls": calls, "tokens": res.get("tokens"), "events": events, "error": None}


def ask_one(rt, item, rep, guard, ask=None):
    """Run one item once. -> the record, or None when the budget ran out while it was running (not recorded)."""
    from src import llm, service
    ask = ask or service.ask
    user = f"eval:{item['id']}:{rep}"
    before = guard.calls_of(user)
    t0 = time.perf_counter()
    try:
        res = ask(item["question"], "", True, item.get("allowed_lectures"), runtime=rt, log=False, user=user)
    except llm.QuotaExceeded:
        raise StopRun("the BullsAI course key reports its budget is used up (HTTP 429 budget exceeded)")
    except Exception as exc:                                   # a gateway or code failure is a RESULT of the run, recorded with its type
        if guard.exhausted:
            return None
        rec = record_of(item, rep, {"status": "exception", "answer_text": "", "grade": "off"}, time.perf_counter() - t0, guard.calls_of(user) - before)
        rec["error"] = type(exc).__name__
        return rec
    if guard.exhausted:
        return None
    return record_of(item, rep, res, time.perf_counter() - t0, guard.calls_of(user) - before)


def run_items(rt, items, run_dir, guard, rep=0, workers=4, ask=None, log=print, out_name="results.jsonl"):
    """Run the items that have no record yet. Returns {"done", "skipped", "stopped"}; "stopped" is '' or why the run ended early."""
    path = Path(run_dir) / out_name
    done = store.done_keys(path, lambda r: (r["id"], r["rep"]))
    todo = [it for it in items if (it["id"], rep) not in done]
    stats = {"done": 0, "skipped": len(items) - len(todo), "stopped": ""}
    stop, lock, n_total = threading.Event(), threading.Lock(), len(todo)

    def work(it):
        if stop.is_set():
            return
        if guard.remaining() < RESERVE:
            stats["stopped"] = stats["stopped"] or f"fewer than {RESERVE} calls left of the cap"
            stop.set()
            return
        try:
            rec = ask_one(rt, it, rep, guard, ask)
        except StopRun as exc:
            stats["stopped"] = str(exc)
            stop.set()
            return
        if rec is None:
            stats["stopped"] = stats["stopped"] or "call budget reached"
            stop.set()
            return
        store.append_jsonl(path, rec)
        with lock:
            stats["done"] += 1
            log(f"[{stats['done'] + stats['skipped']}/{n_total + stats['skipped']}] {it['id']:22} {rec['status']:14} grade={rec['grade']:13} {rec['seconds']:5.1f}s calls={rec['calls']} "
                f"(total {guard.total()}/{guard.cap})")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        list(ex.map(work, todo))
    return stats
