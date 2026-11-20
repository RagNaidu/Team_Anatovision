"""Dr. Inglis's anchor questions: an empty CSV template and the importer. The harness works without them and merges them when present.

Columns: question, expected_key_points (separate points with ';' or new lines), source_lecture_and_page, answerable (yes/no), difficulty (easy/medium/hard), notes.
An 'answerable = no' row is a question the notes do NOT answer: it is scored like an unanswerable item (category not_covered).
"""
import csv
import hashlib
import re
from pathlib import Path

from scripts.accuracy import store
from scripts.accuracy.splits import stratified_split

COLUMNS = ["question", "expected_key_points", "source_lecture_and_page", "answerable", "difficulty", "notes"]


def write_template(path):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow(COLUMNS)
    return p


def _yes(v):
    return str(v).strip().lower() in ("y", "yes", "true", "1")


def _points(v):
    return [x.strip(" -•\t") for x in re.split(r"[;\n]", v or "") if x.strip(" -•\t")]


def parse_rows(rows):
    """Rows (dicts) of the CSV -> (items, problems). A row with no question is skipped and named in `problems` by its line number."""
    items, problems = [], []
    for n, r in enumerate(rows, start=2):
        q = (r.get("question") or "").strip()
        if not q:
            if any((v or "").strip() for v in r.values()):
                problems.append(f"line {n}: no question")
            continue
        ans = _yes(r.get("answerable", "yes")) if (r.get("answerable") or "").strip() else True
        kps = _points(r.get("expected_key_points"))
        if ans and not kps:
            problems.append(f"line {n}: an answerable question needs expected key points")
            continue
        diff = (r.get("difficulty") or "").strip().lower()
        items.append({"id": "anchor-" + hashlib.sha1(q.lower().encode()).hexdigest()[:8], "source": "anchor", "category": "answerable" if ans else "not_covered",
                      "answerable": ans, "question": q, "reference": "; ".join(kps), "key_points": kps, "lecture": (r.get("source_lecture_and_page") or "").strip(),
                      "region": "", "chunk_type": "", "difficulty": diff if diff in ("easy", "medium", "hard") else "n/a", "notes": (r.get("notes") or "").strip(),
                      "expected": "" if ans else "refuse", "status": "FROM DR. INGLIS"})
    return items, problems


def import_csv(path, golden=None):
    """Merge the CSV into golden/anchors.jsonl. Existing anchors keep their id and split; a question already present is not added twice. -> (added, total, problems)."""
    golden = Path(golden or store.golden_dir())
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        items, problems = parse_rows(list(csv.DictReader(f)))
    dest = golden / "anchors.jsonl"
    have = {r["id"]: r for r in store.read_jsonl(dest)}
    new = [i for i in items if i["id"] not in have]
    split = stratified_split(new, lambda it: (it["category"], it["difficulty"]))
    for it in new:
        it["split"] = split[it["id"]]
        have[it["id"]] = it
    store.write_jsonl(dest, list(have.values()))
    return len(new), len(have), problems
