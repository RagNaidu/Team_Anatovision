"""The fake BullsAI used by scripts/loadtest/: per-key cap, 429 injection, outcome rates, latency shape, and that its answers and grades are valid for the REAL pipeline
(parsed by src/citations.py, normalised by src/grader.py). No network except one loopback round trip."""
import asyncio
import json
import random
import socket
import statistics

import pytest

from scripts.loadtest import fake_bullsai as fb
from src import citations as cit
from src import grader

SYSTEM_ANSWER = "You are the study assistant for Dr. Stuart Inglis's anatomy lab. ..."
USER = ('<session>x</session><question>What does the median nerve supply?</question><sources>\n'
        '<source id="S1" kind="course_notes" cite="Lecture 09 - The Hand > Median Nerve" path="Lecture 09 - The Hand > Median Nerve">\nThe median nerve supplies the thenar muscles and the lateral two lumbricals. It passes through the carpal tunnel.\n</source>\n'
        '<source id="S2" kind="course_notes" cite="Lecture 09 - The Hand > Carpal Tunnel" path="Lecture 09 - The Hand > Carpal Tunnel">\nThe carpal tunnel contains nine tendons and the median nerve.\n</source>\n</sources>')


def fake(**kw):
    base = dict(seed=1, answer_median=0.0, answer_p95=0.0, grader_median=0.0, grader_p95=0.0, helper_median=0.0, helper_p95=0.0, rerank_median=0.0, rerank_p95=0.0)
    return fb.Fake(fb.Config(**{**base, **kw}))


def call(f, system, user, key="k1", model="m"):
    body = json.dumps({"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
    return asyncio.run(f.handle("/v1/chat/completions", {"authorization": "Bearer " + key}, body))


def run_many(f, n, system=SYSTEM_ANSWER, user=USER, key="k1"):
    async def go():
        body = json.dumps({"model": "m", "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}).encode()
        return await asyncio.gather(*[f.handle("/v1/chat/completions", {"authorization": "Bearer " + key}, body) for _ in range(n)])
    return asyncio.run(go())


def test_the_per_key_cap_answers_429_with_retry_after_above_the_cap():
    f = fake(key_cap=3, answer_median=0.05, answer_p95=0.05)
    out = run_many(f, 10)
    codes = [o[0] for o in out]
    assert codes.count(200) == 3 and codes.count(429) == 7
    assert all(o[1].get("Retry-After") == "1" for o in out if o[0] == 429)
    snap = f.stats.snapshot()
    assert snap["peak_inflight"] == 3 and snap["peak_inflight_per_key"]["k1"] == 3 and snap["cap_hits"] == 7


def test_the_cap_is_per_key_not_global():
    f = fake(key_cap=2, answer_median=0.05, answer_p95=0.05)
    async def go():
        body = json.dumps({"model": "m", "messages": [{"role": "system", "content": SYSTEM_ANSWER}, {"role": "user", "content": USER}]}).encode()
        return await asyncio.gather(*[f.handle("/v1/chat/completions", {"authorization": "Bearer " + k}, body) for k in ("a", "a", "b", "b")])
    assert [o[0] for o in asyncio.run(go())] == [200, 200, 200, 200]


def test_injection_force_429_and_down_and_grader_down():
    f = fake()
    f.update({"force_429_for": 60})
    assert call(f, SYSTEM_ANSWER, USER)[0] == 429
    f.update({"force_429_for": 0})
    assert call(f, SYSTEM_ANSWER, USER)[0] == 200
    f.update({"down_for": 60})
    assert call(f, SYSTEM_ANSWER, USER) is None                       # the connection is dropped
    f.update({"down_for": 0, "grader_down": True})
    assert call(f, SYSTEM_ANSWER, USER)[0] == 200
    assert call(f, "You are a strict grader. x", "<answer>\nA.\n</answer>")[0] == 503


def test_random_injection_rates_are_roughly_what_was_asked():
    f = fake(p429=0.2, p503=0.1, p_drop=0.05)
    codes = [call(f, SYSTEM_ANSWER, USER) for _ in range(600)]
    n = len(codes)
    assert 0.12 < sum(1 for c in codes if c and c[0] == 429) / n < 0.28
    assert 0.04 < sum(1 for c in codes if c and c[0] == 503) / n < 0.17
    assert 0.01 < sum(1 for c in codes if c is None) / n < 0.11


def test_latency_has_the_asked_median_and_p95():
    rng = random.Random(7)
    xs = sorted(fb.lognormal(6.0, 15.0, rng) for _ in range(4000))
    assert 5.5 < statistics.median(xs) < 6.5 and 13.0 < xs[int(0.95 * len(xs))] < 17.5


@pytest.mark.parametrize("profile,expect", [("default", (0.80, 0.17, 0.03)), ("pessimistic", (0.45, 0.50, 0.05))])
def test_grader_outcome_rates_follow_the_profile(profile, expect):
    cfg = fb.Config(seed=3, **fb.PROFILES[profile])
    f = fb.Fake(cfg)
    outs = [f.grade_outcome("<answer>\nThe notes say: x. [A]\n</answer>") for _ in range(6000)]
    for name, want in zip(("pass", "fix", "fail"), expect):
        assert abs(outs.count(name) / len(outs) - want) < 0.03, name


def test_a_rewritten_answer_is_graded_pass_at_the_second_pass_rate():
    f = fb.Fake(fb.Config(seed=4, second_pass_rate=0.5))
    outs = [f.grade_outcome("<answer>\nPer the notes: x. [A]\n</answer>") for _ in range(3000)]
    assert abs(outs.count("pass") / len(outs) - 0.5) < 0.04 and set(outs) <= {"pass", "fix"}


def test_the_answer_is_valid_for_the_real_pipeline():
    body = call(fake(), SYSTEM_ANSWER, USER)[2]["choices"][0]["message"]["content"]
    d = json.loads(body)
    assert set(d) == {"covered", "basis", "answer", "conflicts", "under_review_addressed", "verified_used", "doubtful_used", "decline_reason"} and d["covered"] is True
    lines = d["answer"].splitlines()
    assert lines[-1] == "Ask for more detail if you need it." and len(lines) <= 8
    plain, found = cit.find_citations(lines[0])
    assert found and found[0] in ("Lecture 09 - The Hand > Median Nerve",) or any("Median Nerve" in str(x) for x in found)
    rew = json.loads(call(fake(), SYSTEM_ANSWER, USER + "<checker_feedback>fix it</checker_feedback>")[2]["choices"][0]["message"]["content"])
    assert rew["answer"] != d["answer"] and rew["answer"].startswith("Per the notes")


def test_no_sources_means_not_covered():
    d = json.loads(call(fake(), SYSTEM_ANSWER, "<question>x</question><sources>\n</sources>")[2]["choices"][0]["message"]["content"])
    assert d["covered"] is False and d["decline_reason"] == "not_in_sources"


@pytest.mark.parametrize("outcome", ["pass", "fix", "fail"])
def test_the_grade_json_passes_the_real_normaliser(outcome):
    user = ('<question>q</question>\n<answer>\nThe notes say: the median nerve supplies the thenar muscles. [Lecture 09 - The Hand > Median Nerve]\n- Carpal Tunnel: it holds nine tendons. [Lecture 09 - The Hand > Carpal Tunnel]\n'
            'Ask for more detail if you need it.\n</answer>\n<passages>\n<passage id="S1" cite="Lecture 09 - The Hand > Median Nerve">\nText.\n</passage>\n<passage id="S2" cite="Lecture 09 - The Hand > Carpal Tunnel">\nText.\n</passage>\n</passages>')
    data = fb.make_grade(user, outcome)
    body = grader.normalise(data, {"S1", "S2"})
    assert body["overall"] == outcome and len(body["claims"]) == 2
    assert [c["cited_ids"] for c in body["claims"]] == [["S1"], ["S2"]]
    assert (body["feedback_for_regen"] == "") == (outcome == "pass")


def test_helper_calls_and_rerank_have_the_right_shape():
    f = fake()
    assert call(f, "Answer with exactly one word: ANATOMY, CLINICAL or OTHER. ...", "What does the sartorius do?")[2]["choices"][0]["message"]["content"] == "ANATOMY"
    assert call(f, "Answer with exactly one word: ANATOMY, CLINICAL or OTHER. ...", "Who won the World Cup?")[2]["choices"][0]["message"]["content"] == "OTHER"
    r = asyncio.run(f.handle("/v1/rerank", {"authorization": "Bearer k"}, json.dumps({"model": "m", "query": "q", "documents": ["a", "b", "c"]}).encode()))
    assert r[0] == 200 and [x["index"] for x in r[2]["results"]] == [0, 1, 2] and all(0 <= x["relevance_score"] <= 1 for x in r[2]["results"])
    assert f.stats.calls["helper"] == 2 and f.stats.calls["rerank"] == 1


def test_a_real_http_round_trip_with_the_openai_client_shape():
    import threading
    import urllib.request
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    f = fake()
    loop = asyncio.new_event_loop()
    th = threading.Thread(target=loop.run_forever, daemon=True)
    th.start()
    fut = asyncio.run_coroutine_threadsafe(fb.serve(f, "127.0.0.1", port), loop)
    import time
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close(); break
        except OSError:
            time.sleep(0.1)
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=json.dumps({"model": "m", "messages": [{"role": "system", "content": SYSTEM_ANSWER}, {"role": "user", "content": USER}]}).encode(),
                                 headers={"Authorization": "Bearer k", "Content-Type": "application/json"})
    out = json.load(urllib.request.urlopen(req, timeout=5))
    assert out["choices"][0]["finish_reason"] == "stop" and json.loads(out["choices"][0]["message"]["content"])["covered"] is True
    stats = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/__stats", timeout=5))
    assert stats["calls"]["answer"] == 1
    fut.cancel()
    time.sleep(0.2)
    loop.call_soon_threadsafe(loop.stop)
    th.join(2)
