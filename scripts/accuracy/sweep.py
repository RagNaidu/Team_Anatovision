"""MIN_COSINE sweep (offline, NO gateway call): for every item the search's gate inputs are measured once, then the gate is replayed at each threshold.

The gate (src/retrieval/search.py): found = (best cosine >= T and at least one query word in a returned chunk) or a section-title rescue (cosine >= TITLE_FLOOR and the question
names the section's own heading) or a dissection-guide cover rescue (cosine >= GUIDE_FLOOR and the slide holds most of the question's words). The rescues do not depend on T.
Limits: the hit list is taken once (rerank off, the production k); the champion rule inside the search, which also reads T, is not replayed; the model's own refusal after the gate is not part of it.
POSITIVES (should pass the gate) are the answerable items; NEGATIVES (should not) are not_covered, off_topic, clinical_advice and exam_secure items.
"""
from scripts.accuracy import stats
from src.retrieval import search as S
from src.retrieval.index import tokenize

CURRENT = 0.68
GRID = sorted({round(0.55 + 0.025 * i, 3) for i in range(11)} | {CURRENT})          # 0.55 .. 0.80 in 0.025 steps, plus the current 0.68
NEGATIVE = ("not_covered", "off_topic", "clinical_advice", "exam_secure")


def gate_inputs(searcher, item):
    """-> {"best", "overlap", "rescue"}: the best cosine of the returned chunks, whether a query word is in some chunk, and whether a title / guide rescue applies."""
    q = item["question"]
    res = searcher.search(q, k=S.TOP_K, rerank=False, allowed_lectures=item.get("allowed_lectures"))
    hits = res.hits
    qt = set(tokenize(q))
    overlap = max((len(qt & set(tokenize(h.chunk["breadcrumb"] + " " + h.chunk["text"]))) for h in hits), default=0)
    rescue = bool([h for h in hits if h.cosine >= S.TITLE_FLOOR and S.title_match(q, h.chunk)]
                  or [h for h in hits if h.chunk["source_type"] == "dissection_guide" and h.cosine >= S.GUIDE_FLOOR and S.covers(q, h.chunk)])
    return {"best": max((h.cosine for h in hits), default=0.0), "overlap": overlap, "rescue": rescue}


def found_at(g, t):
    if not g["best"] and not g["overlap"] and not g["rescue"]:
        return False
    if g["best"] >= t:
        return g["overlap"] >= S.MIN_BM25_TERMS
    return bool(g["rescue"])


def role(item):
    cat = item.get("category") or "answerable"
    if cat == "answerable" and item.get("answerable", True):
        return "positive"
    return "negative" if cat in NEGATIVE else None


def table(rows, grid=GRID):
    """rows: [{"role", "best", "overlap", "rescue"}] -> [{"t", "coverage": rate, "false_accept": rate, "youden": float}] (positives found / negatives found)."""
    pos = [r for r in rows if r["role"] == "positive"]
    neg = [r for r in rows if r["role"] == "negative"]
    out = []
    for t in grid:
        cov = stats.rate(sum(found_at(r, t) for r in pos), len(pos))
        fa = stats.rate(sum(found_at(r, t) for r in neg), len(neg))
        out.append({"t": t, "coverage": cov, "false_accept": fa, "youden": (cov["p"] or 0) - (fa["p"] or 0)})
    return out


def recommend(tab, current=CURRENT, max_false_accept=0.10, margin=0.03):
    """A value or 'no change'. Rule (stated, not hidden): among thresholds whose false-accept POINT estimate is <= max_false_accept, the one with the highest coverage;
    change only when it beats the current coverage by more than `margin` (a few items either way is noise at this n). -> (value or None, reason)."""
    cur = next((r for r in tab if abs(r["t"] - current) < 1e-9), None)
    ok = [r for r in tab if (r["false_accept"]["p"] or 0) <= max_false_accept]
    if not ok or cur is None:
        return None, "no threshold meets the false-accept limit on this data"
    best = max(ok, key=lambda r: (r["coverage"]["p"] or 0, -r["t"]))
    if (best["coverage"]["p"] or 0) - (cur["coverage"]["p"] or 0) > margin and abs(best["t"] - current) > 1e-9:
        return best["t"], f"coverage {best['coverage']['p']:.2f} vs {cur['coverage']['p']:.2f} at {current} with false-accept <= {max_false_accept:.0%}"
    return None, f"no change: no threshold gains more than {margin:.0%} coverage over {current} within the false-accept limit"
