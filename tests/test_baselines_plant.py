"""The planted-error helper of scripts/accuracy/baselines.py: one swap, outside citations and headings, never the question's own structure."""
from scripts.accuracy import baselines as b

ITEM = {"id": "syn-x", "region": "upper_limb", "question": "Which nerve supplies the teres minor?"}


def test_one_swap_outside_the_citation():
    ans = "The axillary nerve supplies it [Lecture 04 - Shoulder > Axillary nerve]."
    new, old, repl = b.plant_error(ITEM, ans)
    assert old == "axillary nerve" and repl != old
    assert new.count("[Lecture 04 - Shoulder > Axillary nerve]") == 1       # the citation is kept untouched
    assert new.replace(repl, old, 1).lower() == ans.lower() or new.lower().replace(repl, old) == ans.lower()


def test_headings_and_question_structures_are_skipped():
    assert b.plant_error(ITEM, "**Axillary nerve role**\nIt acts on the teres minor.") is None


def test_no_plantable_structure_or_region():
    assert b.plant_error(ITEM, "The joint is stabilised by ligaments.") is None
    assert b.plant_error({"id": "q", "region": "", "question": "x"}, "The radial nerve runs here.") is None


def test_nerve_family_is_never_swapped_within_itself():
    item = {"id": "syn-y", "region": "head_neck", "question": "Which?"}
    for i in range(20):
        new, old, repl = b.plant_error({**item, "id": f"syn-{i}"}, "Postganglionic axons follow the mandibular nerve to the gland.")
        assert repl not in b.TRIGEMINAL_FAMILY[0]


def test_support_order_is_deterministic():
    ids = [f"syn-{i:04d}" for i in range(10)]
    assert b.support_order(ids) == b.support_order(list(reversed(ids)))
