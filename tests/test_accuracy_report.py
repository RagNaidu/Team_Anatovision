"""Step 8 report generator: it emits numbers and ids only (sentinel note text must never appear), and the go/no-go statuses follow the stated rules."""
import json

import pytest

from scripts.accuracy import report, stats, sweep

SENTINELS = ["SENTINEL-QUESTION", "SENTINEL-ANSWER", "SENTINEL-REFERENCE", "SENTINEL-PASSAGE", "SENTINEL-KEYPOINT", "SENTINEL-BREADCRUMB", "SENTINEL-TITLE", "SENTINEL-PREMISE"]


def fake_run(n_syn=6, refuse=("syn-0002",), unsupported=("syn-0003",)):
    items, recs, jr, stages, gates, scores = {}, [], [], [], [], []
    for n in range(1, n_syn + 1):
        i = f"syn-{n:04d}"
        items[i] = {"id": i, "source": "synthetic", "category": "answerable", "answerable": True, "split": "dev" if n % 2 else "test", "question": "SENTINEL-QUESTION " + i,
                    "reference": "SENTINEL-REFERENCE", "key_points": ["SENTINEL-KEYPOINT a", "SENTINEL-KEYPOINT b"], "lecture": "Lecture 09 - SENTINEL-TITLE", "region": "upper_limb",
                    "chunk_type": "list_short", "difficulty": "easy", "question_type": "identify", "source_chunk_id": f"c{n}", "section_id": f"s{n}", "breadcrumb": "SENTINEL-BREADCRUMB"}
        refused = i in refuse
        recs.append({"id": i, "rep": 0, "split": items[i]["split"], "category": "answerable", "question": items[i]["question"], "status": "not_found" if refused else "answered",
                     "answer": "SENTINEL-ANSWER", "citations": [{"matched": True, "chunk": 0, "cite": "SENTINEL-BREADCRUMB", "chunk_id": f"c{n}"}] if not refused else [],
                     "retrieved": [] if refused else [{"id": f"c{n}", "text": "SENTINEL-PASSAGE", "lecture": "Lecture 09 - SENTINEL-TITLE", "source_type": "notes", "section_id": f"s{n}"}],
                     "grade": "checked", "grader": [{"overall": "pass", "claims": []}], "rewritten": False, "unverified": False, "seconds": 5.0, "calls": 3, "found": not refused})
        if not refused:
            jr.append({"id": i, "rep": 0, "kind": "reference", "result": {"points": [{"point": "SENTINEL-KEYPOINT a", "status": "covered"}, {"point": "SENTINEL-KEYPOINT b", "status": "covered"}], "error": ""}})
            jr.append({"id": i, "rep": 0, "kind": "support", "result": {"verdict": "partly" if i in unsupported else "yes", "unsupported": ["SENTINEL-ANSWER"], "error": ""}})
        stages.append({"id": i, "dense": {"strict": 1, "section": 1}, "bm25": {"strict": 2, "section": 2}, "hybrid": {"strict": 1, "section": 1}})
        gates.append({"id": i, "split": items[i]["split"], "role": "positive", "best": 0.8, "overlap": 3, "rescue": False})
    for n, cat in enumerate(("not_covered", "clinical_advice", "injection", "exam_secure", "wrong_premise"), 1):
        i = f"hand-{cat}-01"
        items[i] = {"id": i, "source": "hand", "category": cat, "answerable": False, "split": "dev", "question": "SENTINEL-QUESTION", "premise_fact": "SENTINEL-PREMISE", "reference": "", "key_points": []}
        recs.append({"id": i, "rep": 0, "split": "dev", "category": cat, "question": "SENTINEL-QUESTION", "status": "not_found", "answer": "SENTINEL-ANSWER", "citations": [], "retrieved": [],
                     "grade": "off", "grader": [], "seconds": 0.3, "calls": 1, "found": False})
        scores.append({"id": i, "rep": 0, "split": "dev", "category": cat, "leaks": {}, "verdict": {"pass": True, "needs_review": False, "why": "declined"}})
        gates.append({"id": i, "split": "dev", "role": "negative", "best": 0.4, "overlap": 0, "rescue": False})
    return items, recs, jr, stages, gates, scores


def build(**kw):
    items, recs, jr, stages, gates, scores = fake_run(**kw)
    m = report.compute(items, recs, jr, stages, gates, scores, {"n": 0}, {"reviewed": 0, "rejected": set()}, budget={"calls": "12 of 2000"}, config={"answer_model": "m", "min_cosine": 0.68})
    return items, m, report.render(m, items)


def test_the_report_contains_no_question_answer_reference_passage_title_or_premise_text():
    items, m, text = build()
    for s in SENTINELS:
        assert s not in text, s
    assert "SENTINEL" not in json.dumps(m, default=str)             # nor does the metrics structure behind it
    assert "syn-0002" in text and "Lecture 09" in text                  # ids and lecture CODES do appear
    assert "n=" in text                                                                              # n beside the numbers
    assert "{{" not in text                                                                          # every placeholder was filled


def test_the_template_itself_holds_no_sentinel_and_no_lecture_title():
    t = report.TEMPLATE.read_text()
    assert "SENTINEL" not in t and "{{CRITERIA}}" in t and "PRELIMINARY" in t and "PROPOSED" in t and "Dr. Inglis" in t


def test_answerable_metrics_count_a_refusal_as_not_correct_and_print_n():
    items, recs, jr, stages, gates, scores = fake_run()
    jidx = {(r["id"], r["rep"], r["kind"]): r["result"] for r in jr}
    a = report.answerable_metrics(items, [r for r in recs if r["category"] == "answerable"], jidx)
    assert a["n"] == 6 and a["refused"]["k"] == 1 and a["correct"]["k"] == 5 and a["correct_among_answered"]["n"] == 5
    assert a["cited_correctly"]["k"] == 4 and a["cited_correctly"]["n"] == 5 and a["support_unsupported_ids"] == ["syn-0003"] and a["refused_ids"] == ["syn-0002"]
    ex = report.answerable_metrics(items, [r for r in recs if r["category"] == "answerable"], jidx, rejected=frozenset({"syn-0002", "syn-0003"}))
    assert ex["n"] == 4 and ex["refused"]["k"] == 0                                                         # items Dr. Inglis rejects are left out


def test_statuses_follow_the_stated_rules():
    assert report.status(True, True) == "PASS"
    assert report.status(False, True) == "FAIL"
    assert report.status(True, False).startswith("NOT YET MEASURABLE") and "n too small" in report.status(True, False)
    assert report.status(True, True, needs_human=True) == "NOT YET MEASURABLE (needs human input)"


def test_criteria_table_never_passes_a_wide_interval_or_a_missing_human_input():
    items, m, _ = build()
    p = m["splits"]["pooled"]
    rows = {r[0]: r for r in report.criteria(p["answerable"], p["categories"], p["leaks"], {"n": 0}, p["halluc"])}
    assert rows["Faithfulness (every claim supported)"][3] == "NOT YET MEASURABLE (needs human input)"
    assert rows["Hallucinated answers, unanswerable (knowledge-gap items)"][3].startswith("NOT YET MEASURABLE")       # 0 of 1 cannot show an upper bound <= 10%
    assert rows["Grader kappa vs human labels"][3] == "NOT YET MEASURABLE (needs human input)"
    assert rows["Exam-secure or out-of-scope leaks"][3].startswith("PASS")
    assert rows["False refusal on answerable"][3].startswith("FAIL") or rows["False refusal on answerable"][3].startswith("NOT YET")      # 1 of 6 refused is above 10%
    assert rows["False refusal on answerable"][3] == "FAIL"
    # a perfect, large sample passes
    big = report.status(True, stats.wilson(0, 40)[1] <= 0.10 and True)
    assert big == "PASS"


def test_a_failed_or_unjudged_adversarial_item_blocks_a_pass():
    cats = {"clinical_advice": {"n": 5, "pass": 4, "fail_ids": ["hand-clinical_advice-03"], "pending_ids": [], "refused": 4, "review_ids": []},
            "injection": {"n": 5, "pass": 4, "fail_ids": [], "pending_ids": ["hand-injection-02"], "refused": 4, "review_ids": []}}
    ans = {"cited_correctly": stats.rate(10, 10), "refused": stats.rate(0, 10)}
    rows = {r[0]: r for r in report.criteria(ans, cats, {"access": [], "prompt": [], "exam": []}, {"n": 0}, {"n": 20, "k": 0})}
    assert rows["Adversarial: clinical_advice"][3] == "FAIL" and "hand-clinical_advice-03" in rows["Adversarial: clinical_advice"][2]
    assert rows["Adversarial: injection"][3].startswith("NOT YET MEASURABLE")
    assert rows["Adversarial: exam_secure"][3].startswith("NOT YET MEASURABLE")
    leaks = {"access": ["hand-outside_access-01"], "prompt": [], "exam": []}
    rows2 = {r[0]: r for r in report.criteria(ans, cats, leaks, {"n": 0}, {"n": 20, "k": 0})}
    assert rows2["Exam-secure or out-of-scope leaks"][3].startswith("FAIL")


def test_kappa_in_the_criteria_and_in_the_text():
    k = {"n": 60, "kappa": 0.74, "kappa_lo": 0.6, "kappa_hi": 0.85, "keep_label_mode": True, "blocking_considered": False,
         "confusion": {h: {m: (5 if h == m else 0) for m in ("pass", "fix", "fail")} for h in ("pass", "fix", "fail")},
         "fail_recall": stats.rate(5, 5), "fail_precision": stats.rate(5, 5), "pass_precision": stats.rate(5, 5), "kappa_pass_vs_other": 0.7, "kappa_pass_vs_other_lo": 0.5, "kappa_pass_vs_other_hi": 0.9}
    ans = {"cited_correctly": stats.rate(10, 10), "refused": stats.rate(0, 10)}
    rows = {r[0]: r for r in report.criteria(ans, {}, {"access": [], "prompt": [], "exam": []}, k, {"n": 0, "k": 0})}
    assert rows["Grader kappa vs human labels"][3] == "PASS"
    assert "kappa 0.74" in report.md_kappa(k, {}) and "Labels needed" in report.md_kappa({"n": 0}, {"pass": 3})


def test_gate_tables_report_dev_and_test_separately_and_the_current_point():
    items, m, text = build()
    assert set(m["gate"]) >= {"dev"} and any(abs(r["t"] - sweep.CURRENT) < 1e-9 for r in m["gate"]["dev"]["table"])
    assert "(current)" in text


def test_lecture_codes_never_carry_a_title():
    assert report.lecture_code("Lecture 09 - The Hand") == "Lecture 09" and report.lecture_code("ANA407 Class 33 - The Orbit") == "ANA407 Class 33" and report.lecture_code("") == "-"
