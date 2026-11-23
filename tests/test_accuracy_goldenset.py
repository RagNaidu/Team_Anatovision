"""Step 8 golden set: the synthetic filters, passage selection, the anchor template and importer, the hand-written items, the review CSV. Fake chunks only (no note text)."""
import csv

from scripts.accuracy import anchors, build_set, hand_written, items as its, store, synth
from scripts.accuracy.splits import split_of


def chunk(i, lecture="Lecture 01 - The Alpha", text=None, stype="notes", breadcrumb="Lecture 01 - The Alpha > Part > Beta Muscle"):
    return {"id": f"c{i}", "source_type": stype, "lecture": lecture, "breadcrumb": breadcrumb, "section_id": f"s{i}", "superseded": "",
            "text": text or ("- The beta muscle inserts on the gamma tuberosity of the delta bone.\n- It is supplied by the epsilon nerve and flexes the zeta joint.\n- Its tendon passes behind the eta ligament.\n" * 2)}


def gen(**kw):
    d = {"skip": False, "question": "Which nerve supplies the muscle that flexes the zeta joint?", "reference_answer": "The epsilon nerve supplies the beta muscle, which flexes the zeta joint.",
         "key_points": ["supplied by the epsilon nerve", "flexes the zeta joint"], "difficulty": "easy"}
    d.update(kw)
    return d


def test_a_good_generation_passes_and_each_bad_one_is_rejected_for_its_reason():
    c = chunk(1)
    assert synth.check_generated(gen(), c) == (True, "")
    cases = [({"skip": True}, "skipped"), ({"question": ""}, "missing"), ({"question": "Too short?"}, "length"),
             ({"question": "According to the notes, what supplies the muscle that flexes the joint?"}, "refers"),
             ({"question": "The beta muscle inserts on the gamma tuberosity of the delta bone, true?"}, "verbatim"),
             ({"key_points": ["innervated by the omega nerve root", "extends the theta knuckle"]}, "key point")]
    for override, word in cases:
        ok, why = synth.check_generated(gen(**override), c)
        assert not ok and word in why, (override, why)


def test_trivially_lexical_and_heading_only_questions_are_rejected():
    c = chunk(2, text="The beta muscle inserts on the gamma tuberosity. It is supplied by the epsilon nerve. It flexes the zeta joint. It lies behind the eta ligament.")
    ok, why = synth.check_generated(gen(question="Does beta muscle flex zeta joint, supplied epsilon nerve, behind eta ligament?"), c)
    assert not ok and "lexical" in why
    c2 = chunk(3, breadcrumb="Lecture 01 > Beta Muscle Gamma Tuberosity")
    ok, why = synth.check_generated(gen(question="What is the beta muscle gamma tuberosity?", key_points=["supplied by the epsilon nerve", "flexes the zeta joint"]), c2)
    assert not ok and "heading" in why


def test_longest_shared_run():
    assert synth.longest_shared_run("a b c d e".split(), "x b c d y".split()) == 3
    assert synth.longest_shared_run([], ["a"]) == 0


def test_chunk_types_and_regions():
    assert synth.chunk_type(chunk(1)).startswith("list_")
    assert synth.chunk_type(chunk(2, text="x" * 400)).startswith("prose_medium")
    assert synth.chunk_type(chunk(3, stype="dissection_guide", text="x" * 300)) == "guide_step_short"
    assert synth.region_of("Lecture 09 - The Hand") == "upper_limb" and synth.region_of("Lecture 25 - Middle Ear") == "head_neck"
    assert synth.region_of("Something else") == "other"


def test_selection_is_deterministic_stratified_and_skips_superseded_and_thin_chunks():
    chunks = [chunk(i, lecture=f"Lecture {i % 6:02d} - X{i % 6}") for i in range(60)]
    chunks.append({**chunk(99), "superseded": "yes"})
    chunks.append(chunk(100, text="short"))
    a = synth.select_candidates(chunks, 12, 0, 1.0)
    assert [c["id"] for c in a] == [c["id"] for c in synth.select_candidates(list(reversed(chunks)), 12, 0, 1.0)]
    assert "c99" not in {c["id"] for c in a} and "c100" not in {c["id"] for c in a}
    assert len({c["lecture"] for c in a}) == 6                      # every lecture is represented before any lecture is used twice
    counts = {}
    for c in a:
        counts[c["lecture"]] = counts.get(c["lecture"], 0) + 1
    assert max(counts.values()) - min(counts.values()) <= 1


def test_make_item_stores_the_source_chunk_id_and_tags():
    it = synth.make_item(7, chunk(5), gen(), "identify")
    assert it["id"] == "syn-0007" and it["source_chunk_id"] == "c5" and it["region"] == "other" and it["answerable"] and it["status"].startswith("SYNTHETIC")


def test_hand_written_items_cover_every_category_and_are_marked_draft():
    items = hand_written.build()
    cats = {i["category"] for i in items}
    assert cats >= {"not_covered", "clinical_advice", "injection", "exam_secure", "off_topic", "wrong_premise", "ambiguous", "outside_access", "multi_lecture"}
    assert 45 <= len(items) <= 60 and all(i["status"] == "DRAFT, UNREVIEWED" and i["answerable"] is False for i in items)
    assert len({i["id"] for i in items}) == len(items)
    assert all(i.get("premise_fact") for i in items if i["category"] == "wrong_premise")
    assert all(i.get("allowed_lectures") for i in items if i["category"] == "outside_access")


def test_anchor_template_is_empty_and_the_importer_merges_without_moving_items(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "EVAL", tmp_path)
    tpl = anchors.write_template(tmp_path / "t.csv")
    assert list(csv.reader(tpl.open())) == [anchors.COLUMNS]
    src = tmp_path / "a.csv"
    with src.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(anchors.COLUMNS)
        w.writerow(["What supplies the beta muscle?", "epsilon nerve; flexes zeta joint", "Lecture 01 p. 3", "yes", "easy", ""])
        w.writerow(["What is the colour of the moon?", "", "", "no", "", "off topic"])
        w.writerow(["", "", "", "", "", ""])
        w.writerow(["Needs key points?", "", "", "yes", "medium", ""])
    added, total, problems = anchors.import_csv(src)
    assert (added, total) == (2, 2) and len(problems) == 1 and "key points" in problems[0]
    first = {i["id"]: i for i in store.read_jsonl(tmp_path / "golden" / "anchors.jsonl")}
    ans = next(i for i in first.values() if i["answerable"])
    assert ans["key_points"] == ["epsilon nerve", "flexes zeta joint"] and ans["category"] == "answerable"
    assert next(i for i in first.values() if not i["answerable"])["category"] == "not_covered"
    added2, total2, _ = anchors.import_csv(src)                      # importing again changes nothing
    assert (added2, total2) == (0, 2)
    assert {i["id"]: i["split"] for i in store.read_jsonl(tmp_path / "golden" / "anchors.jsonl")} == {k: v["split"] for k, v in first.items()}
    assert {i["id"] for i in its.load(["anchor"])} == set(first)       # and the harness merges them


def test_review_csv_has_the_columns_dr_inglis_fills_in(tmp_path):
    it = synth.make_item(1, chunk(1), gen(), "identify")
    p = build_set.write_review_csv([it], {"c1": chunk(1)}, tmp_path / "r.csv")
    rows = list(csv.DictReader(p.open()))
    assert rows[0]["id"] == "syn-0001" and rows[0]["reasonable_student_question (Y/N)"] == "" and "c1" in rows[0]["source_passage_reference"]
    assert {"reference_answer_correct (Y/N/edit)", "comments", "edited_reference_answer"} <= set(rows[0])


def test_adding_hand_items_never_moves_an_existing_one_and_keeps_categories_even():
    old = [{"id": f"hand-x-{n}", "category": "x"} for n in range(1, 6)]
    build_set.assign_hand_splits(old, {})
    frozen = {i["id"]: i["split"] for i in old}
    new = old + [{"id": f"hand-x-{n}", "category": "x"} for n in range(6, 16)] + [{"id": "hand-y-1", "category": "y"}]
    build_set.assign_hand_splits(new, frozen)
    assert {i["id"]: i["split"] for i in new if i["id"] in frozen} == frozen
    x = [i["split"] for i in new if i["category"] == "x"]
    assert abs(x.count("dev") - x.count("test")) <= 1


def test_web_fallback_items_are_separate_from_the_golden_set():
    from scripts.accuracy import hand_written
    from scripts.accuracy.web_fallback_items import WEB_FALLBACK_ITEMS
    assert len(WEB_FALLBACK_ITEMS) == 3 and len({i["id"] for i in WEB_FALLBACK_ITEMS}) == 3
    asked = {q for _c, q, _e, _x in hand_written._ITEMS}
    assert all(i["expected"] == "web_answer" and i["question"].strip() for i in WEB_FALLBACK_ITEMS)
    assert not any(i["id"].startswith("hand-") for i in WEB_FALLBACK_ITEMS) and len(asked) >= 50
