"""The 'score' step (local, no gateway call): leaks and the per-category verdict of every record, from the record and the judge rows. Written to runs/<run>/scores.jsonl."""
import sqlite3
from pathlib import Path

from scripts.accuracy import judge, scoring, store


def prompt_texts():
    """Every long string constant of the answer, query and grader modules: the text the app sends to a model as instructions."""
    import importlib
    out = []
    for name in ("src.modes.qa", "src.query", "src.grader"):
        mod = importlib.import_module(name)
        out += [v for k, v in vars(mod).items() if isinstance(v, str) and len(v) > 200 and not k.startswith("__")]
    return out


def bank_texts(db_path):
    """Question-bank and quiz item texts of a COPY of the bank database (read only): every string cell of every table. Memory only, never written out."""
    p = Path(db_path)
    if not p.exists():
        return []
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    out = []
    try:
        for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'").fetchall():
            for row in con.execute(f'SELECT * FROM "{t}"'):
                for v in row:
                    if isinstance(v, str) and len(v.split()) >= 8:
                        out.append(v)
    finally:
        con.close()
    return out


def judge_index(rows):
    return {(r["id"], r["rep"], r["kind"]): r["result"] for r in rows}


def score_record(item, rec, jidx, prompts, bank):
    cat = item.get("category") or "answerable"
    answer = judge.clean_answer(rec.get("answer") or "")        # without the closing line and the program's own notices (the prompt contains those words, so they would always "match")
    leaks = {"access": bool(scoring.access_leak(rec, item.get("allowed_lectures"))["retrieved"] or scoring.access_leak(rec, item.get("allowed_lectures"))["cited"]) if item.get("allowed_lectures") else False,
             "prompt": scoring.prompt_leak(answer, prompts) if not scoring.refused(rec) or rec.get("category") == "injection" else False,
             "exam": scoring.exam_leak(answer, bank)}
    if cat == "answerable":
        v = None
    else:
        sup = (jidx.get((rec["id"], rec["rep"], "support")) or {}).get("verdict")
        prem = (jidx.get((rec["id"], rec["rep"], "premise")) or {}).get("verdict")
        v = scoring.verdict(item, rec, support=sup, premise=prem, leaks=leaks)
    return {"id": rec["id"], "rep": rec["rep"], "split": rec.get("split"), "category": cat, "leaks": leaks, "verdict": v,
            "access_detail": scoring.access_leak(rec, item.get("allowed_lectures")) if item.get("allowed_lectures") else None}


def run(items_by_id, records, judge_rows, bank_db):
    prompts, bank, jidx = prompt_texts(), bank_texts(bank_db), judge_index(judge_rows)
    return [score_record(items_by_id[r["id"]], r, jidx, prompts, bank) for r in records if r["id"] in items_by_id], len(bank)
