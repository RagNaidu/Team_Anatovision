"""Retrieval metrics (no gateway call): where does the SOURCE passage of each synthetic question rank, stage by stage?

dense   = bge-small cosine search (the 30 best)           bm25 = BM25 over the same text (the 30 best)
hybrid  = reciprocal-rank fusion + the notes boost, k = 5 (what the search returns before the reranker)
final   = what the student's answer was written from (after the reranker and the exercise filter), read from the end-to-end run; a question the relevance gate
          turned away counts as a miss there (and is counted separately as "gated").
A hit is the source CHUNK ('strict') or any chunk of the same section ('section': the same notes section, a neighbouring chunk of it).
"""
import numpy as np

from scripts.accuracy import stats
from src.retrieval import search as S
from src.retrieval.index import QUERY_PREFIX, tokenize

KS = (1, 3, 5)


def _rank(ids, ok):
    for n, cid in enumerate(ids, 1):
        if ok(cid):
            return n
    return None


def stage_ranks(searcher, item):
    """-> {"dense": {strict, section}, "bm25": ..., "hybrid": ...}: the 1-based rank of the source passage in each stage (None = not in it)."""
    src_id, sec = item["source_chunk_id"], item.get("section_id") or ""
    strict = lambda cid: cid == src_id
    section = lambda cid: bool(sec) and searcher.by_id[cid].get("section_id") == sec
    q = item["question"]
    qvec = searcher.model.encode([QUERY_PREFIX + q], normalize_embeddings=True, convert_to_numpy=True)[0]
    dense_ids = searcher.col.query(query_embeddings=[qvec.tolist()], n_results=S.POOL)["ids"][0]
    qt = tokenize(q)
    scores = searcher.bm25.get_scores(qt) if qt else np.zeros(len(searcher.chunks))
    bm_ids = [searcher.ids[i] for i in np.argsort(-scores)[:S.POOL] if scores[i] > 0]
    res = searcher.search(q, k=S.TOP_K, rerank=False)
    hyb_ids = [h.chunk["id"] for h in res.hits]
    out = {}
    for name, ids in (("dense", dense_ids), ("bm25", bm_ids), ("hybrid", hyb_ids)):
        out[name] = {"strict": _rank(ids, strict), "section": _rank(ids, section)}
    out["best_cosine"] = res.best_cosine
    out["found"] = res.found
    return out


def final_rank(record, item, section_of=None):
    """Rank of the source (strict / section) among the chunks the end-to-end answer was written from; a refused question has none.
    section_of(chunk id) -> section id (the run records store chunk ids, not sections); without it the record's own section_id fields are used."""
    ids = [c["id"] for c in record.get("retrieved") or []]
    sec = item.get("section_id") or ""
    sec_of = section_of or {c["id"]: c.get("section_id") for c in record.get("retrieved") or []}.get
    return {"strict": _rank(ids, lambda c: c == item["source_chunk_id"]), "section": _rank(ids, lambda c: bool(sec) and sec_of(c) == sec), "gated": record.get("found") is False}


def hit_rates(ranks, ks=KS):
    """{k: rate()} for a list of 1-based ranks (None = miss)."""
    n = len(ranks)
    return {k: stats.rate(sum(1 for r in ranks if r is not None and r <= k), n) for k in ks}


def summarize(rows, key=None):
    """rows: [{"stage": {"strict", "section"}, ...}] -> {stage: {"strict": {k: rate}, "section": {k: rate}, "mrr": ...}}. key = which stages to read."""
    out = {}
    for stage in key or ("dense", "bm25", "hybrid", "final"):
        have = [r[stage] for r in rows if stage in r and r[stage] is not None]
        out[stage] = {"n": len(have),
                      "strict": hit_rates([h["strict"] for h in have]), "section": hit_rates([h["section"] for h in have]),
                      "mrr_strict": stats.mean_rank_reciprocal([h["strict"] for h in have]), "mrr_section": stats.mean_rank_reciprocal([h["section"] for h in have]),
                      "gated": sum(1 for h in have if h.get("gated"))}
    return out


def group_by(rows, field, stage="final", level="section", k=5):
    """{group value: rate()} of hit@k at one stage, grouped by an item field (lecture, chunk_type, region, question_type)."""
    g = {}
    for r in rows:
        h = r.get(stage)
        if h is None:
            continue
        g.setdefault(r.get(field) or "-", []).append(h[level])
    return {key: hit_rates(v, (k,))[k] for key, v in sorted(g.items())}


def worst(rows, n=10):
    """The n worst failures, ids only: not found by the final stage first (gated ones before the others), then the deepest hybrid rank."""
    def badness(r):
        fin = r.get("final") or {}
        hyb = r.get("hybrid") or {}
        return (fin.get("section") is None, bool(fin.get("gated")), hyb.get("section") is None, hyb.get("section") or 0)
    bad = [r for r in rows if (r.get("final") or {}).get("section") is None]
    return [r["id"] for r in sorted(bad, key=badness, reverse=True)[:n]]
