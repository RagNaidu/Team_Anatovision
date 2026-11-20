"""Step 8 accuracy harness: statistics against known values, the deterministic split, the call budget cap, resume after a stop. No gateway, no note text."""
import json

import pytest

from scripts.accuracy import budget, run as runner, stats, store
from scripts.accuracy.splits import balance, split_of, stratified_split


# ---- Wilson interval and kappa against known values --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("k,n,lo,hi", [(5, 10, 0.2366, 0.7634), (0, 10, 0.0, 0.2775), (10, 10, 0.7225, 1.0), (95, 100, 0.8882, 0.9784), (1, 2, 0.0945, 0.9055)])
def test_wilson_matches_published_values(k, n, lo, hi):
    a, b = stats.wilson(k, n)
    assert a == pytest.approx(lo, abs=5e-4) and b == pytest.approx(hi, abs=5e-4)


def test_wilson_with_no_data_is_the_whole_range_and_rate_keeps_n():
    assert stats.wilson(0, 0) == (0.0, 1.0)
    r = stats.rate(3, 12)
    assert (r["k"], r["n"]) == (3, 12) and r["lo"] < 0.25 < r["hi"]
    assert "n=12" in stats.fmt_rate(r) and "n=0" in stats.fmt_rate(stats.rate(0, 0))


def test_kappa_known_table():
    # rater A: a=25 b=25; rater B: a=30 b=20; observed agreement 0.7, chance 0.5 -> kappa 0.4
    pairs = [("a", "a")] * 20 + [("a", "b")] * 5 + [("b", "a")] * 10 + [("b", "b")] * 15
    assert stats.cohen_kappa(pairs) == pytest.approx(0.4)


def test_kappa_edges():
    assert stats.cohen_kappa([("a", "a"), ("b", "b"), ("c", "c")]) == pytest.approx(1.0)
    assert stats.cohen_kappa([("a", "a")] * 4) is None          # one single label on both sides: undefined, never 1.0 by accident
    assert stats.cohen_kappa([]) is None


def test_bootstrap_kappa_interval_contains_the_estimate_and_is_reproducible():
    pairs = [("pass", "pass")] * 30 + [("pass", "fix")] * 6 + [("fix", "fix")] * 12 + [("fail", "fail")] * 9 + [("fail", "fix")] * 3
    k, lo, hi = stats.bootstrap_kappa(pairs)
    assert lo < k < hi and stats.bootstrap_kappa(pairs) == (k, lo, hi)


def test_recall_precision_and_confusion():
    pairs = [("fail", "fail")] * 8 + [("fail", "pass")] * 2 + [("pass", "fail")] * 4 + [("pass", "pass")] * 6
    rec, prec = stats.recall_precision(pairs, "fail")
    assert (rec["k"], rec["n"]) == (8, 10) and (prec["k"], prec["n"]) == (8, 12)
    c = stats.confusion(pairs, ["pass", "fail"])
    assert c["fail"]["pass"] == 2 and c["pass"]["fail"] == 4


def test_mrr():
    assert stats.mean_rank_reciprocal([1, 2, None, 4]) == pytest.approx((1 + 0.5 + 0 + 0.25) / 4)


# ---- the split -----------------------------------------------------------------------------------------------------------------------------------
def _items(n, stratum="s"):
    return [{"id": f"x-{stratum}-{i}", "stratum": stratum} for i in range(n)]


def test_split_of_is_pure_and_roughly_even():
    ids = [f"item-{i}" for i in range(2000)]
    assert [split_of(i) for i in ids] == [split_of(i) for i in ids]
    dev = sum(split_of(i) == "dev" for i in ids)
    assert 900 < dev < 1100


def test_stratified_split_is_deterministic_and_never_more_than_one_apart():
    items = _items(7, "a") + _items(4, "b") + _items(1, "c")
    one = stratified_split(items, lambda i: i["stratum"])
    two = stratified_split(list(reversed(items)), lambda i: i["stratum"])
    assert one == two                                           # the order of the input does not matter
    for stratum, c in balance([{"id": k} for k in one], lambda it: it["id"].split("-")[1]).items():
        pass
    for s in "abc":
        d = sum(1 for i in items if i["stratum"] == s and one[i["id"]] == "dev")
        t = sum(1 for i in items if i["stratum"] == s and one[i["id"]] == "test")
        assert abs(d - t) <= 1


def test_items_keep_a_stored_split_so_later_additions_never_move_them(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "EVAL", tmp_path)
    from scripts.accuracy import items as its
    store.write_jsonl(store.golden_dir() / "synthetic.jsonl", [{"id": "s-1", "question": "q", "split": "test"}, {"id": "s-2", "question": "q"}])
    got = {i["id"]: i["split"] for i in its.load(["synthetic"])}
    assert got["s-1"] == "test" and got["s-2"] == split_of("s-2")


# ---- the call budget: cap, persistence, resume ---------------------------------------------------------------------------------------------
def test_guard_counts_persists_and_refuses_at_the_cap(tmp_path):
    g = budget.Guard(tmp_path / "b.db", cap=3)
    for _ in range(3):
        g.take("u")
    with pytest.raises(budget.BudgetExhausted):
        g.take("u")
    assert g.exhausted and g.total() == 3 and g.remaining() == 0
    g2 = budget.Guard(tmp_path / "b.db", cap=3)                  # a restart does not reset the count
    assert g2.total() == 3
    with pytest.raises(budget.BudgetExhausted):
        g2.take("u")


def test_install_wraps_gateway_slot_and_never_passes_the_cap(tmp_path):
    from src import gateway
    g = budget.Guard(tmp_path / "b.db", cap=2)
    undo = budget.install(g)
    try:
        with gateway.slot():
            pass
        with gateway.slot():
            pass
        with pytest.raises(budget.BudgetExhausted):
            with gateway.slot():
                raise AssertionError("a third request must never be sent")
    finally:
        undo()
    assert g.total() == 2


def _fake_ask(guard, per_item=3):
    def ask(question, body, brief, allowed, *, runtime, log, user, **kw):
        for _ in range(per_item):
            guard.take(user)
        return {"status": "answered", "answer_text": "a", "citations": [], "retrieved_chunks": [], "events": [], "grade": "checked", "tokens": {}}
    return ask


def test_run_stops_cleanly_at_the_cap_and_resumes_without_repeating_items(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RESERVE", 1)
    items = [{"id": f"i-{n}", "question": "q", "category": "answerable"} for n in range(10)]
    run_dir = tmp_path / "run"
    g = budget.Guard(tmp_path / "b.db", cap=14)                  # 4 whole items of 3 calls fit; the fifth is refused at the call
    st = runner.run_items(None, items, run_dir, g, workers=1, ask=_fake_ask(g), log=lambda *_: None)
    got = store.read_jsonl(run_dir / "results.jsonl")
    assert st["stopped"] and g.total() <= 14 and len(got) == 4
    assert all(r["calls"] == 3 for r in got)
    assert len({r["id"] for r in got}) == len(got)               # the item the cap interrupted is NOT recorded
    g2 = budget.Guard(tmp_path / "b.db", cap=100)                # "raise the cap" and resume
    st2 = runner.run_items(None, items, run_dir, g2, workers=1, ask=_fake_ask(g2), log=lambda *_: None)
    got2 = store.read_jsonl(run_dir / "results.jsonl")
    assert not st2["stopped"] and st2["skipped"] == 4 and sorted(r["id"] for r in got2) == sorted(i["id"] for i in items)


def test_a_half_written_last_line_is_ignored_and_the_item_runs_again(tmp_path):
    p = tmp_path / "results.jsonl"
    p.write_text(json.dumps({"id": "a", "rep": 0}) + "\n" + '{"id": "b", "re')
    assert store.done_keys(p, lambda r: (r["id"], r["rep"])) == {("a", 0)}


def test_run_does_not_start_an_item_with_too_few_calls_left(tmp_path):
    g = budget.Guard(tmp_path / "b.db", cap=runner.RESERVE - 1)
    st = runner.run_items(None, [{"id": "i", "question": "q"}], tmp_path / "r", g, workers=1, ask=_fake_ask(g), log=lambda *_: None)
    assert st["stopped"] and st["done"] == 0 and not (tmp_path / "r" / "results.jsonl").exists()
