"""Stability: the same answerable DEV items run again (reps 1 and 2; rep 0 is the main run). How often does the grade, the refusal, or the core claim change?"""
import random

from scripts.accuracy import judge, scoring

SEED = 650


def select(items, n=30, seed=SEED):
    """n answerable items, spread over regions (round-robin), chosen by a seeded shuffle: deterministic."""
    pool = sorted((i for i in items if i.get("category", "answerable") == "answerable" and i.get("answerable", True)), key=lambda i: i["id"])
    rng = random.Random(seed)
    rng.shuffle(pool)
    groups = {}
    for i in pool:
        groups.setdefault(i.get("region") or "-", []).append(i)
    out = []
    while len(out) < n and any(groups.values()):
        for region in sorted(groups):
            if groups[region] and len(out) < n:
                out.append(groups[region].pop(0))
    return out


def citation_set(rec):
    return {c["chunk_id"] for c in rec.get("citations") or [] if c.get("chunk_id")}


def jaccard(a, b):
    return 1.0 if not a and not b else len(a & b) / len(a | b)


def summarize(records, ref_outcomes):
    """records: all records (any rep) of the stability items; ref_outcomes: {(id, rep): reference outcome}. -> numbers only:
    per item the reps seen; how many items changed grade / refusal / reference outcome between reps; mean Jaccard of the cited chunks between rep pairs."""
    by = {}
    for r in records:
        by.setdefault(r["id"], {})[r["rep"]] = r
    items = {i: reps for i, reps in by.items() if len(reps) >= 2}
    changed = {"grade": 0, "refusal": 0, "reference_outcome": 0, "core_claim_or_grade": 0}
    jac = []
    for i, reps in items.items():
        rs = [reps[k] for k in sorted(reps)]
        g = len({r["grade"] for r in rs}) > 1
        f = len({scoring.refused(r) for r in rs}) > 1
        outs = {ref_outcomes.get((i, k)) for k in sorted(reps)} - {None}
        o = len(outs) > 1
        changed["grade"] += g
        changed["refusal"] += f
        changed["reference_outcome"] += o
        changed["core_claim_or_grade"] += (g or f or o)
        for x in range(len(rs)):
            for y in range(x + 1, len(rs)):
                jac.append(jaccard(citation_set(rs[x]), citation_set(rs[y])))
    return {"n_items": len(items), "changed": changed, "mean_citation_jaccard": (sum(jac) / len(jac)) if jac else None, "min_reps": min((len(v) for v in items.values()), default=0)}
