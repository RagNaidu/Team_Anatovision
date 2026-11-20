"""Step 8 grader calibration: the sheet is blind, labels import, kappa / confusion / FAIL recall, the 'labels needed' path. Fake answers only."""
import csv

import pytest

from scripts.accuracy import label_sheet as L, stats


def rec(i, overall, rep=0, lecture="L1", status="answered"):
    return {"id": f"i{i}", "rep": rep, "status": status, "question": f"Q{i}?", "answer": f"Line one [C{i}].\n\nLine two [C{i}].\n\nAsk for more detail if you need it.", "grade": "checked",
            "grader": [{"overall": overall, "claims": [{"text": "SECRET-CLAIM"}], "feedback_for_regen": "SECRET-FEEDBACK"}], "retrieved": [{"text": f"PASSAGE {i}", "lecture": lecture}],
            "citations": [{"matched": True, "chunk": 0, "cite": f"C{i}"}]}


def test_sample_takes_every_nonpass_up_to_twenty_each_then_passes_one_per_question():
    recs = [rec(i, "pass") for i in range(100)] + [rec(200 + i, "fix") for i in range(3)] + [rec(300 + i, "fail") for i in range(25)] + [rec(0, "pass", rep=1)]
    picked, avail = L.sample(recs)
    assert avail == {"pass": 101, "fix": 3, "fail": 25} and len(picked) == 60
    assert sum(L.grader_overall(r) == "fail" for r in picked) == 20 and sum(L.grader_overall(r) == "fix" for r in picked) == 3
    pass_ids = [r["id"] for r in picked if L.grader_overall(r) == "pass"]
    assert len(pass_ids) == len(set(pass_ids)) == 37
    assert [r["id"] for r in L.sample(recs)[0]] == [r["id"] for r in picked]                 # deterministic


def test_sample_with_few_nonpasses_is_filled_with_passes_and_refusals_are_never_sampled():
    recs = [rec(i, "pass") for i in range(70)] + [rec(900, "fail", status="not_found"), rec(901, "fail")]
    picked, avail = L.sample(recs)
    assert avail["fail"] == 1 and len(picked) == 60 and all(r["status"] == "answered" for r in picked)


def test_the_sheet_is_blind_to_the_grader_and_the_key_is_kept_apart(tmp_path):
    recs = [rec(i, "pass") for i in range(10)] + [rec(50, "fail")]
    rows, key, _ = L.build(recs, {}, size=8)
    p = L.write_sheet(rows, tmp_path / "s.csv")
    text = p.read_text()
    data = list(csv.reader(p.open()))
    assert data[1] == L.COLUMNS and not any("grader" in c.lower() or "overall" in c.lower() for c in data[1])      # no grader column
    for banned in ("SECRET-CLAIM", "SECRET-FEEDBACK", "overall", "grader"):
        assert banned not in "\n".join(",".join(r) for r in data[2:]), banned
    assert "PASSAGE" in text and "L1:" in text and "Ask for more detail" not in text
    assert {k["label_id"] for k in key} == {r["label_id"] for r in rows} and all(k["grader"] in L.LABELS for k in key)
    assert [r["label_id"] for r in rows] == sorted(r["label_id"] for r in rows) and all(r["label_id"].startswith("A") for r in rows)


def test_read_sheet_skips_blank_labels_and_rejects_an_unknown_label(tmp_path):
    p = tmp_path / "s.csv"
    with p.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["instructions"])
        w.writerow(L.COLUMNS)
        w.writerow(["A001", "q", "a", "p", "PASS", "", "ok"])
        w.writerow(["A002", "q", "a", "p", "", "", ""])
        w.writerow(["A003", "q", "a", "p", "fix", "L2", ""])
    got = L.read_sheet(p)
    assert [(g["label_id"], g["label"], g["unsupported_lines"]) for g in got] == [("A001", "pass", ""), ("A003", "fix", "L2")]
    with p.open("a", newline="") as f:
        csv.writer(f).writerow(["A004", "q", "a", "p", "maybe", "", ""])
    with pytest.raises(ValueError):
        L.read_sheet(p)


def test_agreement_confusion_recall_precision_and_thresholds():
    key = [{"label_id": f"A{i}", "grader": g} for i, g in enumerate(["pass"] * 30 + ["fix"] * 8 + ["fail"] * 12)]
    human = (["pass"] * 28 + ["fix"] * 2) + (["fix"] * 6 + ["fail"] * 2) + (["fail"] * 10 + ["fix"] * 2)
    labels = [{"label_id": f"A{i}", "label": h} for i, h in enumerate(human)]
    a = L.agreement(labels, key)
    assert a["n"] == 50 and a["confusion"]["pass"]["pass"] == 28 and a["confusion"]["fail"]["fix"] == 2
    assert a["fail_recall"]["k"] == 10 and a["fail_recall"]["n"] == 12 and a["fail_precision"]["k"] == 10 and a["fail_precision"]["n"] == 12
    assert a["kappa"] == pytest.approx(stats.cohen_kappa(list(zip(human, [k["grader"] for k in key]))))
    assert a["keep_label_mode"] == (a["kappa"] >= 0.7) and a["blocking_considered"] is False or a["kappa"] >= 0.8
    perfect = L.agreement([{"label_id": k["label_id"], "label": k["grader"]} for k in key], key)
    assert perfect["kappa"] == pytest.approx(1.0) and perfect["blocking_considered"] is True


def test_no_labels_means_labels_needed_and_never_a_kappa_from_another_model():
    assert L.agreement([], [{"label_id": "A1", "grader": "pass"}]) == {"n": 0}
    assert L.grader_distribution([rec(1, "pass"), rec(2, "fail"), rec(3, "pass")]) == {"pass": 2, "fail": 1}


def test_two_raters_and_the_correctness_sample():
    a = [{"label_id": "A1", "label": "pass"}, {"label_id": "A2", "label": "fix"}, {"label_id": "A3", "label": "fail"}, {"label_id": "A4", "label": "pass"}]
    assert L.two_raters(a, a)["kappa"] == pytest.approx(1.0) and L.two_raters(a, [])["n"] == 0
    items = {f"i{i}": {"reference": "ref", "key_points": ["k1", "k2"]} for i in range(40)}
    recs = [{**rec(i, "pass"), "category": "answerable"} for i in range(40)]
    s = L.correctness_sample(recs, items, n=30)
    assert len(s) == 30 and all("SECRET" not in str(r) for r in s) and s[0]["key_points"] == "k1 | k2"
