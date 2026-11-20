"""Step 8 retrieval metrics: ranks, hit@k, MRR, grouping, the worst-failure list. Fake ranks only."""
import pytest

from scripts.accuracy import retrieval, stats


def test_rank_and_hit_rates():
    assert retrieval._rank(["a", "b", "c"], lambda x: x == "c") == 3 and retrieval._rank(["a"], lambda x: x == "z") is None
    h = retrieval.hit_rates([1, 2, 5, None, 3])
    assert (h[1]["k"], h[3]["k"], h[5]["k"]) == (1, 3, 4) and h[5]["n"] == 5


def test_summarize_reports_each_stage_with_n_and_mrr():
    rows = [{"dense": {"strict": 1, "section": 1}, "bm25": {"strict": None, "section": 2}, "hybrid": {"strict": 1, "section": 1}, "final": {"strict": 2, "section": 2, "gated": False}},
            {"dense": {"strict": 4, "section": 4}, "bm25": {"strict": 1, "section": 1}, "hybrid": {"strict": 3, "section": 3}, "final": {"strict": None, "section": None, "gated": True}}]
    s = retrieval.summarize(rows)
    assert s["dense"]["n"] == 2 and s["dense"]["strict"][1]["k"] == 1 and s["bm25"]["strict"][5]["k"] == 1
    assert s["final"]["gated"] == 1 and s["hybrid"]["mrr_strict"] == pytest.approx((1 + 1 / 3) / 2)


def test_final_rank_reads_the_chunks_the_answer_was_written_from_and_a_refusal_has_none():
    item = {"source_chunk_id": "c2", "section_id": "S1"}
    rec = {"retrieved": [{"id": "c9", "section_id": "S9"}, {"id": "c3", "section_id": "S1"}], "found": True}
    assert retrieval.final_rank(rec, item) == {"strict": None, "section": 2, "gated": False}
    assert retrieval.final_rank({"retrieved": [], "found": False}, item) == {"strict": None, "section": None, "gated": True}


def test_group_by_and_worst():
    rows = [{"id": "a", "lecture": "L1", "final": {"section": 1}, "hybrid": {"section": 1}}, {"id": "b", "lecture": "L1", "final": {"section": None, "gated": True}, "hybrid": {"section": None}},
            {"id": "c", "lecture": "L2", "final": {"section": None, "gated": False}, "hybrid": {"section": 4}}, {"id": "d", "lecture": "L2", "final": {"section": 7}, "hybrid": {"section": 7}}]
    g = retrieval.group_by(rows, "lecture")
    assert g["L1"]["n"] == 2 and g["L1"]["k"] == 1 and g["L2"]["k"] == 0
    assert retrieval.worst(rows, 10) == ["b", "c"]               # a gated miss is worse than an ungated one; found items are not failures
    assert retrieval.worst(rows, 1) == ["b"]
