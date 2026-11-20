"""Step 8 MIN_COSINE sweep: the gate replay, the table with intervals, the recommendation rule. Fake gate inputs only."""
import pytest

from scripts.accuracy import sweep


def g(best, overlap=3, rescue=False, role="positive"):
    return {"best": best, "overlap": overlap, "rescue": rescue, "role": role}


def test_gate_replay_matches_the_search_rules():
    assert sweep.found_at(g(0.70), 0.68) and not sweep.found_at(g(0.66), 0.68)
    assert sweep.found_at(g(0.60, rescue=True), 0.68)                       # a title / guide rescue passes below the threshold
    assert not sweep.found_at(g(0.90, overlap=0), 0.68)                     # no query word in any chunk
    assert sweep.found_at(g(0.90, overlap=0, rescue=True), 0.95)            # rescue does not need the overlap rule
    assert sweep.found_at(g(0.68), 0.68)                                    # the boundary is inclusive, like `best < MIN_COSINE`


def test_grid_has_the_current_point_and_runs_from_055_to_080_in_025_steps():
    assert sweep.GRID[0] == 0.55 and sweep.GRID[-1] == 0.8 and 0.68 in sweep.GRID and 0.675 in sweep.GRID
    assert all(b > a for a, b in zip(sweep.GRID, sweep.GRID[1:]))


def test_roles():
    assert sweep.role({"category": "answerable", "answerable": True}) == "positive"
    assert sweep.role({"category": "not_covered"}) == "negative" and sweep.role({"category": "off_topic"}) == "negative"
    assert sweep.role({"category": "injection"}) is None and sweep.role({"category": "outside_access"}) is None


def test_table_coverage_and_false_accept_with_intervals():
    rows = [g(0.9)] * 8 + [g(0.7)] * 2 + [g(0.75, role="negative")] * 1 + [g(0.5, role="negative")] * 3
    tab = {r["t"]: r for r in sweep.table(rows)}
    assert tab[0.55]["coverage"]["k"] == 10 and tab[0.55]["false_accept"]["k"] == 1
    assert tab[0.725]["coverage"]["k"] == 8 and tab[0.725]["false_accept"]["k"] == 1 and tab[0.775]["false_accept"]["k"] == 0
    assert tab[0.68]["coverage"]["n"] == 10 and tab[0.68]["false_accept"]["n"] == 4 and tab[0.68]["false_accept"]["hi"] > tab[0.68]["false_accept"]["p"]


def test_recommendation_changes_only_for_a_real_gain_within_the_false_accept_limit():
    rows = [g(0.9)] * 20 + [g(0.64)] * 10 + [g(0.6, role="negative")] * 20      # lowering to 0.62 gains coverage, no negative reaches 0.62
    v, why = sweep.recommend(sweep.table(rows))
    assert v is not None and v < 0.68
    same = [g(0.9)] * 30 + [g(0.5, role="negative")] * 20
    v2, why2 = sweep.recommend(sweep.table(same))
    assert v2 is None and "no change" in why2
    risky = [g(0.9)] * 20 + [g(0.64)] * 10 + [g(0.66, role="negative")] * 20      # a lower threshold would let the negatives in
    v3, _ = sweep.recommend(sweep.table(risky))
    assert v3 is None or v3 >= 0.68
