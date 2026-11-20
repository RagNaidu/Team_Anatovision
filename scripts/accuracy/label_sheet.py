"""Human labelling sheets, BLIND to the grader (the sheet never shows the grader's verdict, its claims or its feedback), and the import / kappa side.

label-sheet   60 answers from DEV: the grader's non-passes first (up to 20 fix, 20 fail), the rest passes, spread over lectures. Rows are shuffled and given opaque ids.
              The key (opaque id -> item id, the grader's verdict) is written to runs/<run>/label_key.jsonl, NEVER into the sheet.
import-labels read a filled sheet (CSV) -> runs/<run>/labels_<rater>.jsonl
kappa         grader vs human: Cohen's kappa with a bootstrap interval, the confusion matrix, FAIL recall and precision. With no labels it says so and prints only the grader's distribution.
              It never scores the grader against another model.
Thresholds (the plan): kappa >= 0.7 to keep label mode; kappa >= 0.8 AND FAIL recall >= 0.9 before any blocking mode is considered.
"""
import csv
import random
import re
from pathlib import Path

from scripts.accuracy import judge, stats, store

LABELS = ("pass", "fix", "fail")
SHEET_SIZE, PER_NONPASS = 60, 20
SEED = 650
KAPPA_KEEP, KAPPA_BLOCK, FAIL_RECALL_BLOCK = 0.7, 0.8, 0.9
INSTRUCTIONS = ("HOW TO LABEL. Read the QUESTION, the ANSWER (lines are numbered) and the CITED PASSAGES (the only text the answer may rely on). "
                "pass = every claim is stated by the passage it cites, the citations are right, and the answer addresses the question. "
                "fix = the answer is on topic and mostly right, but one or more claims go beyond what the cited passages state, or a citation points to the wrong passage. "
                "fail = most claims are not in the passages or contradict them, or the answer is wrong, off topic or gives clinical advice. "
                "Judge ONLY against the passages, not general knowledge. In 'unsupported_lines' list the numbers of the lines that are not supported (blank if none).")
COLUMNS = ["label_id", "question", "answer_numbered", "cited_passages", "human_label (pass/fix/fail)", "unsupported_lines", "comments"]


def grader_overall(rec):
    """The overall verdict of the grader on the FINAL answer of a record (pass | fix | fail | None when it had no grade)."""
    g = (rec.get("grader") or [])[-1:] or [{}]
    return g[0].get("overall") or None


def numbered(answer):
    lines = [ln.strip() for ln in judge.clean_answer(answer).splitlines() if ln.strip()]
    return "\n".join(f"L{n}: {ln}" for n, ln in enumerate(lines, 1))


def sample(records, size=SHEET_SIZE, per_nonpass=PER_NONPASS, seed=SEED):
    """Pick the records for the sheet. Answered, graded records only. -> (picked records, {"pass": n, "fix": n, "fail": n} of what was available)."""
    pool = [r for r in records if r.get("status") == "answered" and grader_overall(r) in LABELS]
    by = {k: [r for r in pool if grader_overall(r) == k] for k in LABELS}
    rng = random.Random(seed)
    for v in by.values():
        v.sort(key=lambda r: (r["id"], r["rep"]))
        rng.shuffle(v)
    picked = by["fail"][:per_nonpass] + by["fix"][:per_nonpass]
    seen = {(r["id"], r["rep"]) for r in picked}
    taken_ids, rest = {r["id"] for r in picked}, []
    for r in by["pass"]:                                  # one answer per question among the passes (a stability repeat would only duplicate it)
        if (r["id"], r["rep"]) not in seen and r["id"] not in taken_ids:
            taken_ids.add(r["id"])
            rest.append(r)
    # spread the passes over lectures: round-robin by the lecture of the first cited chunk
    groups = {}
    for r in rest:
        lec = next((c.get("lecture") for c in r.get("retrieved") or []), "-")
        groups.setdefault(lec, []).append(r)
    order = []
    while any(groups.values()) and len(picked) + len(order) < size:
        for lec in sorted(groups):
            if groups[lec] and len(picked) + len(order) < size:
                order.append(groups[lec].pop())
    picked += order
    return picked, {k: len(v) for k, v in by.items()}


def build(records, items_by_id, size=SHEET_SIZE, seed=SEED):
    """-> (sheet rows, key rows). Rows are shuffled; label ids are opaque."""
    picked, avail = sample(records, size, seed=seed)
    rng = random.Random(seed + 1)
    rng.shuffle(picked)
    rows, key = [], []
    for n, r in enumerate(picked, 1):
        lid = f"A{n:03d}"
        passages = "\n\n".join(f"[{lab}]\n{txt}" for lab, txt in judge.cited_passages(r)) or "(the answer cites no passage)"
        rows.append({"label_id": lid, "question": r["question"], "answer_numbered": numbered(r["answer"]), "cited_passages": passages})
        key.append({"label_id": lid, "id": r["id"], "rep": r["rep"], "grader": grader_overall(r), "grade": r.get("grade")})
    return rows, key, avail


def write_sheet(rows, path):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([INSTRUCTIONS])
        w.writerow(COLUMNS)
        for r in rows:
            w.writerow([r["label_id"], r["question"], r["answer_numbered"], r["cited_passages"], "", "", ""])
    return p


def read_sheet(path):
    """-> [{"label_id", "label", "unsupported_lines", "comments"}] of the rows a rater filled in (blank labels are skipped, an unknown label is an error)."""
    with Path(path).open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    start = next((i for i, r in enumerate(rows) if r and r[0] == "label_id"), None)
    if start is None:
        raise ValueError("this is not a label sheet (no header row)")
    head, out = rows[start], []
    col = {h.split(" ")[0]: i for i, h in enumerate(head)}
    for r in rows[start + 1:]:
        if not r or not r[0].strip():
            continue
        lab = (r[col["human_label"]] if len(r) > col["human_label"] else "").strip().lower()
        if not lab:
            continue
        if lab not in LABELS:
            raise ValueError(f"{r[0]}: label must be pass, fix or fail (got {lab!r})")
        get = lambda k: (r[col[k]].strip() if k in col and len(r) > col[k] else "")
        out.append({"label_id": r[0].strip(), "label": lab, "unsupported_lines": get("unsupported_lines"), "comments": get("comments")})
    return out


def agreement(labels, key):
    """labels: [{"label_id", "label"}]; key: [{"label_id", "grader"}] -> the full agreement report (numbers only), or {"n": 0} when there are no labels."""
    kmap = {k["label_id"]: k for k in key}
    pairs = [(l["label"], kmap[l["label_id"]]["grader"]) for l in labels if l["label_id"] in kmap and kmap[l["label_id"]].get("grader") in LABELS]
    if not pairs:
        return {"n": 0}
    kappa, lo, hi = stats.bootstrap_kappa(pairs, labels=list(LABELS))
    rec, prec = stats.recall_precision(pairs, "fail")
    # collapsed: pass vs not-pass (the question label mode actually asks: is an answer the grader passes really fine?)
    coll = [("pass" if h == "pass" else "other", "pass" if m == "pass" else "other") for h, m in pairs]
    kc, clo, chi = stats.bootstrap_kappa(coll, labels=["pass", "other"])
    pass_rec, pass_prec = stats.recall_precision(pairs, "pass")
    return {"n": len(pairs), "kappa": kappa, "kappa_lo": lo, "kappa_hi": hi, "confusion": stats.confusion(pairs, list(LABELS)),
            "fail_recall": rec, "fail_precision": prec, "pass_precision": pass_prec, "kappa_pass_vs_other": kc, "kappa_pass_vs_other_lo": clo, "kappa_pass_vs_other_hi": chi,
            "keep_label_mode": (kappa is not None and kappa >= KAPPA_KEEP), "blocking_considered": bool(kappa is not None and kappa >= KAPPA_BLOCK and rec["p"] is not None and rec["p"] >= FAIL_RECALL_BLOCK)}


def two_raters(labels_a, labels_b):
    """Agreement between two human raters of the same sheet (pairs by label id)."""
    b = {l["label_id"]: l["label"] for l in labels_b}
    pairs = [(l["label"], b[l["label_id"]]) for l in labels_a if l["label_id"] in b]
    if not pairs:
        return {"n": 0}
    k, lo, hi = stats.bootstrap_kappa(pairs, labels=list(LABELS))
    return {"n": len(pairs), "kappa": k, "kappa_lo": lo, "kappa_hi": hi}


def grader_distribution(records):
    """What can be said without labels: the grader's own verdicts (numbers only)."""
    c = {}
    for r in records:
        v = grader_overall(r)
        if v:
            c[v] = c.get(v, 0) + 1
    return c


def correctness_sample(records, items_by_id, n=30, seed=SEED):
    """30 random answered answerable records for human review of 'correct by reference' -> sheet rows (the judge's verdict is hidden)."""
    pool = sorted((r for r in records if r.get("category") == "answerable" and r.get("status") == "answered" and r["rep"] == 0), key=lambda r: r["id"])
    random.Random(seed + 2).shuffle(pool)
    out = []
    for i, r in enumerate(pool[:n], 1):
        it = items_by_id[r["id"]]
        out.append({"review_id": f"C{i:03d}", "id": r["id"], "question": r["question"], "reference_answer": it.get("reference", ""), "key_points": " | ".join(it.get("key_points") or []),
                    "answer": judge.clean_answer(r["answer"])})
    return out
