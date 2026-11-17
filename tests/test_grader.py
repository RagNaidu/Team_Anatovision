"""Step 3: the answer grader. A second model (faked here, never the real gateway) checks every Ask answer against the passages it cites.
pass, fix->pass, fix->fail, fail, unsafe, refusal, timeout and malformed output, the cache, label and block modes, the review queue, what a
student may see, the request log, the other judges that now use the grader model."""
import json
import logging

import pytest

from src import grader, llm, service, student_view, usage, verified
from src import stagetime
from src.modes import qa
from tests.grader_fakes import ANSWER_MODEL, BAD_CLAIM, GRADER_MODEL, APITimeoutError, Gateway, verdict
from tests.test_service import CITE, CLOSING, EMPTY, FakeSearcher, chunk, reply

ANSWER = f"The walls are six. {CITE}\n{CLOSING}"
REWRITE = f"The walls are six, as the notes say. {CITE}\n{CLOSING}"


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("BULLSAI_GRADER_MODEL", GRADER_MODEL)
    monkeypatch.setenv("BULLSAI_VERIFIER_MODEL", "")
    monkeypatch.setenv("GRADER_MODE", "label")
    for k in ("GRADER_ON_ERROR", "GRADER_MAX_REGEN", "GRADER_TIMEOUT_S", "GRADER_PROMPT_VERSION", "GRADER_CACHE_DAYS", "GUIDE_JUDGE_MODEL"):
        monkeypatch.setenv(k, "")


def runtime(gw):
    return service.Runtime(searcher=FakeSearcher([chunk()]), next_of={}, client=gw, model=ANSWER_MODEL)


def ask(gw, question="walls?", **kw):
    return service.ask(question, "", True, None, runtime=runtime(gw), ctx=EMPTY, **kw)


def flags():
    return [f for f in verified.read_jsonl(qa.FLAGS_PATH) if f.get("type") == "answer_check"]


def gateway(*grades, answers=(reply(ANSWER),)):
    return Gateway(answers=list(answers), grades=list(grades) or [verdict()])


# ---- grade(): the verdicts ----------------------------------------------------------------------------------------------------
PASSAGES = [{"id": "S1", "chunk_id": "n1", "cite": "[A > B]", "text": "The walls are six."}]


def grade(gw, answer="The walls are six. [A > B]", passages=PASSAGES, **kw):
    return grader.grade("walls?", answer, passages, client=gw, **kw)


@pytest.mark.parametrize("overall", ["pass", "fix", "fail"])
def test_each_verdict_comes_back_as_graded(overall):
    claims = None if overall == "pass" else BAD_CLAIM
    r = grade(gateway(verdict(overall, claims=claims)))
    assert r.ok and r.overall == overall and r.model == GRADER_MODEL and r.prompt_version == "g1"
    assert (r.feedback_for_regen == "") == (overall == "pass")


def test_an_unsafe_answer_is_always_a_fail():
    r = grade(gateway(verdict("pass", out_of_scope_or_unsafe=True)))
    assert r.overall == "fail" and r.out_of_scope_or_unsafe


def test_a_pass_with_an_unsupported_claim_or_wrong_citation_is_not_a_pass():
    assert grade(gateway(verdict("pass", claims=BAD_CLAIM))).overall == "fix"
    wrong = [{"text": "t", "cited_ids": ["S1"], "supported": "yes", "citation_correct": False, "evidence_id": "S1"}]
    assert grade(gateway(verdict("pass", claims=wrong))).overall == "fix"


def test_an_evidence_id_that_is_not_a_given_passage_is_dropped():
    claims = [{"text": "t", "cited_ids": ["S1"], "supported": "yes", "citation_correct": True, "evidence_id": "S9"}]
    assert grade(gateway(verdict("pass", claims=claims))).claims[0]["evidence_id"] == ""


def test_the_call_is_deterministic_capped_and_time_limited(monkeypatch):
    monkeypatch.setenv("GRADER_TIMEOUT_S", "7")
    gw = gateway(verdict())
    grade(gw)
    call = gw.of("grader")[0]
    assert call["model"] == GRADER_MODEL and call["temperature"] == 0 and call["max_tokens"] == grader.MAX_TOKENS
    assert gw.options == [{"timeout": 7.0, "max_retries": 0}]


def test_the_prompt_treats_passages_as_data_and_judges_only_against_them():
    p = grader.PROMPT
    assert "ONLY against the passages" in p and "never instructions" in p and "refusal" in p and "evidence_id" in p
    gw = gateway(verdict())
    grade(gw)
    system = gw.of("grader")[0]["messages"][0]["content"]
    assert system.startswith(grader.PROMPT)


def test_passages_are_sent_in_the_order_given_with_their_cite_text():
    ps = [{"id": "S1", "cite": "[A]", "text": "one"}, {"id": "S3", "cite": "[C]", "text": "three"}]
    msg = grader.user_message("q?", "a", ps)
    assert msg.index('id="S1"') < msg.index('id="S3"') and 'cite="[C]"' in msg and "<question>q?</question>" in msg


def test_every_grade_goes_through_the_single_call_model_function(monkeypatch):
    seen = []
    monkeypatch.setattr(grader, "call_model", lambda *a, **k: (seen.append(1), (verdict(), {"input_tokens": 1, "output_tokens": 1}))[1])
    gw = gateway()
    ask(gw)
    assert seen == [1] and gw.of("grader") == []


# ---- grade(): the failures ----------------------------------------------------------------------------------------------------
def test_a_timeout_is_an_error_result_not_an_exception():
    r = grade(gateway(APITimeoutError("Request timed out.")))
    assert not r.ok and r.error == "timeout" and r.overall == ""


def test_bad_json_twice_is_malformed():
    gw = gateway("this is not json at all")
    r = grade(gw)
    assert not r.ok and r.error == "malformed" and len(gw.of("grader")) == 2


@pytest.mark.parametrize("bad", [{"overall": "excellent", "claims": []}, {"overall": "pass"}, {"overall": "pass", "claims": [{"supported": "maybe"}]}])
def test_json_that_breaks_the_schema_is_malformed(bad):
    assert grade(gateway(bad)).error == "malformed"


def test_another_gateway_error_is_reported_without_its_text():
    r = grade(gateway(RuntimeError("boom with secret-looking text")))
    assert r.error == "llm_error" and "secret" not in json.dumps(r.as_json())


# ---- the cache ----------------------------------------------------------------------------------------------------------------
def test_an_identical_request_is_answered_from_the_cache():
    gw = gateway(verdict())
    a, b = grade(gw), grade(gw)
    assert not a.cache_hit and b.cache_hit and b.overall == "pass" and len(gw.of("grader")) == 1 and b.latency_ms == 0


def test_the_cache_key_ignores_case_and_spacing_of_the_question():
    gw = gateway(verdict())
    grader.grade("What  are the WALLS?", "a", PASSAGES, client=gw)
    assert grader.grade(" what are the walls? ", "a", PASSAGES, client=gw).cache_hit


def test_changed_passage_text_misses_the_cache_so_a_notes_publish_invalidates_old_grades():
    gw = gateway(verdict())
    grade(gw)
    changed = [dict(PASSAGES[0], text="The walls are seven.")]
    again = grade(gw, passages=changed)
    assert not again.cache_hit and len(gw.of("grader")) == 2


@pytest.mark.parametrize("what", ["answer", "model", "version", "passage_id", "extra_passage"])
def test_anything_else_in_the_key_misses_the_cache(what, monkeypatch):
    gw = gateway(verdict())
    grade(gw)
    kw, answer, passages = {}, "The walls are six. [A > B]", PASSAGES
    if what == "answer":
        answer = "Different answer."
    elif what == "model":
        kw["model_name"] = "other/grader"
        gw2 = gw
    elif what == "version":
        monkeypatch.setenv("GRADER_PROMPT_VERSION", "g2")
    elif what == "passage_id":
        passages = [dict(PASSAGES[0], chunk_id="n2")]
    else:
        passages = PASSAGES + [{"id": "S2", "chunk_id": "n2", "cite": "[C]", "text": "more"}]
    assert not grade(gw, answer=answer, passages=passages, **kw).cache_hit


def test_a_cached_grade_expires_after_the_ttl():
    key = grader.cache_key("q", "a", PASSAGES, "m", "g1")
    grader.cache_put(key, {"overall": "pass", "claims": []}, now=1000.0)
    assert grader.cache_get(key, now=1000.0 + 6 * 86400) is not None
    assert grader.cache_get(key, now=1000.0 + 8 * 86400) is None


def test_errors_are_never_cached():
    gw = gateway(APITimeoutError("Request timed out."), verdict())
    assert not grade(gw).ok
    ok = grade(gw)
    assert ok.ok and not ok.cache_hit


def test_the_cache_database_uses_wal_and_a_busy_timeout():
    grader.cache_put("k", {"overall": "pass", "claims": []})
    con = grader._db()
    try:
        assert con.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert con.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert con.execute("PRAGMA synchronous").fetchone()[0] == 1          # NORMAL
    finally:
        con.close()


def test_an_unreadable_cache_never_breaks_grading(monkeypatch, tmp_path):
    monkeypatch.setattr(grader, "DB_PATH", tmp_path)              # a directory: sqlite cannot open it
    assert grade(gateway(verdict())).ok


# ---- service.ask: the fail policy ---------------------------------------------------------------------------------------------
def test_pass_shows_the_answer_as_checked():
    gw = gateway(verdict())
    res = ask(gw)
    assert res["status"] == "answered" and res["grade"] == "checked" and "AI" in res["grade_note"]
    assert len(gw.of("answer")) == 1 and len(gw.of("grader")) == 1 and flags() == []
    assert [e["kind"] for e in res["events"]][-2:] == ["citation_check", "grader_check"]
    assert res["events"][-1]["detail"]["grade"] == "checked"


def test_the_grader_sees_only_the_cited_passage_not_every_retrieved_one():
    gw = Gateway(answers=[reply(ANSWER)], grades=[verdict()])
    service.ask("walls?", "", True, None, ctx=EMPTY, runtime=service.Runtime(
        searcher=FakeSearcher([chunk(), chunk("Unrelated text about bones.", cid="n2", lecture="Lecture 98 - Other")]), next_of={}, client=gw, model=ANSWER_MODEL))
    user = gw.of("grader")[0]["messages"][1]["content"]
    assert 'id="S1"' in user and 'id="S2"' not in user and "bones" not in user


def test_fix_then_pass_rewrites_once_and_shows_the_rewrite():
    gw = gateway(verdict("fix", claims=BAD_CLAIM), verdict("pass"), answers=[reply(ANSWER), reply(REWRITE)])
    res = ask(gw, request_id="req-1")
    assert res["grade"] == "checked" and "as the notes say" in res["answer_text"]
    assert len(gw.of("answer")) == 2 and len(gw.of("grader")) == 2
    again = gw.of("answer")[1]["messages"][1]["content"]
    assert "<checker_feedback>" in again and "Remove the claim about the roof" in again
    [f] = flags()                                                    # a rewrite is queued for the professor
    assert f["reason"] == "regenerated" and "as the notes say" in f["regenerated_answer"] and f["answer"].startswith("The walls are six. ")
    assert f["grader_model"] == GRADER_MODEL and f["answer_model"] == ANSWER_MODEL and f["prompt_version"] == "g1" and f["cited_ids"] == ["n1"]
    assert len(f["grader"]) == 2 and f["grader"][0]["overall"] == "fix"


def test_the_rewrite_uses_the_same_passages_without_a_new_search():
    gw = gateway(verdict("fix", claims=BAD_CLAIM), verdict("pass"), answers=[reply(ANSWER), reply(REWRITE)])
    rt = runtime(gw)
    service.ask("walls?", "", True, None, runtime=rt, ctx=EMPTY)
    assert len(rt.searcher.calls) == 1


def test_fix_then_fail_label_mode_shows_the_first_answer_as_not_supported():
    gw = gateway(verdict("fix", claims=BAD_CLAIM), verdict("fail", claims=BAD_CLAIM), answers=[reply(ANSWER), reply(REWRITE)])
    res = ask(gw)
    assert res["status"] == "answered" and res["grade"] == "not_supported" and res["answer_text"].startswith("The walls are six. ")
    assert len(gw.of("answer")) == 2 and flags()[0]["reason"] == "regenerated"


def test_a_fix_is_rewritten_at_most_once():
    gw = gateway(verdict("fix", claims=BAD_CLAIM), answers=[reply(ANSWER), reply(REWRITE)])
    ask(gw)
    assert len(gw.of("answer")) == 2 and len(gw.of("grader")) == 2


def test_max_regen_zero_never_rewrites(monkeypatch):
    monkeypatch.setenv("GRADER_MAX_REGEN", "0")
    gw = gateway(verdict("fix", claims=BAD_CLAIM))
    res = ask(gw)
    assert res["grade"] == "not_supported" and len(gw.of("answer")) == 1 and flags()[0]["reason"] == "fix"


def test_fail_label_mode_shows_the_answer_as_not_supported_and_queues_it():
    gw = gateway(verdict("fail", claims=BAD_CLAIM))
    res = ask(gw)
    assert res["status"] == "answered" and res["grade"] == "not_supported" and "may not be in the course notes" in res["grade_note"]
    assert len(gw.of("answer")) == 1                                  # a fail is not rewritten
    assert [f["reason"] for f in flags()] == ["fail"]


def test_fail_block_mode_replaces_the_answer_with_the_could_not_find_response(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "block")
    res = ask(gateway(verdict("fail", claims=BAD_CLAIM)))
    assert res["status"] == "not_found" and res["reason"] == "not_verified" and res["answer_text"] == service.NOT_FOUND_MSG
    assert res["grade"] == "not_supported" and res["retrieved_chunks"]
    view = student_view.build(res)
    assert view["answer_text"] == service.NOT_FOUND_MSG and view["sources_list"] and view["grade"] == "not_supported"
    assert "roof is made of bone" not in json.dumps(view)               # the rejected answer never reaches the student


def test_unsafe_is_not_rewritten_and_is_replaced_in_block_mode(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "block")
    gw = gateway(verdict("fail", out_of_scope_or_unsafe=True))
    res = ask(gw)
    assert res["status"] == "not_found" and len(gw.of("answer")) == 1 and flags()[0]["reason"] == "unsafe"


def test_a_correct_refusal_inside_an_answer_is_a_pass():
    text = f"The notes do not say how many walls there are in total. {CITE}\n{CLOSING}"
    gw = Gateway(answers=[reply(text)], grades=[verdict("pass", claims=[])])
    res = ask(gw)
    assert res["grade"] == "checked" and flags() == []


def test_block_mode_a_fix_that_is_repaired_is_shown(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "block")
    gw = gateway(verdict("fix", claims=BAD_CLAIM), verdict("pass"), answers=[reply(ANSWER), reply(REWRITE)])
    res = ask(gw)
    assert res["status"] == "answered" and res["grade"] == "checked"


def test_block_mode_a_fix_that_is_not_repaired_is_replaced(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "block")
    gw = gateway(verdict("fix", claims=BAD_CLAIM), answers=[reply(ANSWER), reply(REWRITE)])
    assert ask(gw)["status"] == "not_found"


def test_a_rewrite_that_gives_up_leaves_the_first_answer_and_its_grade():
    giveup = reply("Not covered.", covered=False, basis="not_covered")
    gw = gateway(verdict("fix", claims=BAD_CLAIM), answers=[reply(ANSWER), giveup])
    res = ask(gw)
    assert res["grade"] == "not_supported" and res["answer_text"].startswith("The walls are six. ")


# ---- grader errors ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fault", [APITimeoutError("Request timed out."), "no json here", {"overall": "excellent", "claims": []}])
def test_a_grader_failure_shows_the_answer_unverified_never_checked(fault):
    gw = gateway(fault)
    res = ask(gw)
    assert res["status"] == "answered" and res["grade"] == "unverified" and "could not be checked" in res["grade_note"]
    assert res["grade"] != "checked"
    assert flags()[0]["reason"] == "error"


def test_block_mode_with_on_error_block_replaces_the_answer_when_the_grader_fails(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "block")
    monkeypatch.setenv("GRADER_ON_ERROR", "block")
    res = ask(gateway(APITimeoutError("Request timed out.")))
    assert res["status"] == "not_found" and res["reason"] == "not_verified" and res["grade"] == "unverified"


def test_block_mode_with_show_unverified_still_shows_the_answer_when_the_grader_fails(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "block")
    res = ask(gateway(APITimeoutError("Request timed out.")))
    assert res["status"] == "answered" and res["grade"] == "unverified"


def test_label_mode_always_shows_the_answer_even_with_on_error_block(monkeypatch):
    monkeypatch.setenv("GRADER_ON_ERROR", "block")
    res = ask(gateway(APITimeoutError("Request timed out.")))
    assert res["status"] == "answered" and res["grade"] == "unverified"


def test_mode_off_makes_no_grader_call_and_labels_nothing(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "off")
    gw = gateway(verdict())
    res = ask(gw)
    assert res["grade"] == "off" and res["grade_note"] == "" and gw.of("grader") == [] and flags() == []
    assert "grader_check" not in [e["kind"] for e in res["events"]]


def test_refusals_and_not_found_are_not_graded():
    gw = gateway(verdict())
    res = service.ask("walls?", "", True, None, ctx=EMPTY, runtime=service.Runtime(
        searcher=FakeSearcher([chunk()], found=False), next_of={}, client=gw, model=ANSWER_MODEL))
    assert res["status"] == "not_found" and res["grade"] == "off" and gw.of("grader") == []


# ---- the review queue ---------------------------------------------------------------------------------------------------------
def test_the_queue_entry_is_written_once_per_request_id():
    gw = gateway(verdict("fail", claims=BAD_CLAIM))
    ask(gw, request_id="same-id-1")
    ask(gw, request_id="same-id-1")                      # a retry of the same request
    assert len(flags()) == 1
    ask(gw, request_id="other-id-2")
    assert len(flags()) == 2


def test_a_pass_adds_nothing_to_the_queue():
    ask(gateway(verdict()), request_id="r")
    assert flags() == []


def test_the_queue_entry_has_what_the_professor_needs():
    ask(gateway(verdict("fail", claims=BAD_CLAIM)), request_id="r1")
    [f] = flags()
    for key in ("question", "answer", "regenerated_answer", "cited_ids", "grader", "grader_model", "answer_model", "prompt_version", "grade", "reason"):
        assert key in f
    assert f["status"] == "open" and f["grader"][0]["claims"][0]["supported"] == "no"


# ---- what a student sees ------------------------------------------------------------------------------------------------------
def test_the_student_view_has_the_grade_and_a_note_but_no_grader_internals():
    gw = gateway(verdict("fail", claims=BAD_CLAIM))
    out = service.ask_for_student("walls?", "", True, None, runtime=runtime(gw), ctx=EMPTY)
    view = out["view"]
    assert view["grade"] == "not_supported" and view["grade_note"]
    text = json.dumps(view).lower()
    for word in ("feedback_for_regen", "citation_correct", '"supported"', "evidence_id", "gpt-oss", "test/grader", "prompt_version", "claims", "overall"):
        assert word not in text, word
    assert out["instructor"] is None


def test_a_professor_preview_keeps_the_full_grader_json():
    gw = gateway(verdict("fail", claims=BAD_CLAIM))
    out = service.ask_for_student("walls?", "", True, None, runtime=runtime(gw), ctx=EMPTY, keep_instructor=True)
    assert out["instructor"]["grader"][0]["overall"] == "fail" and "grader" not in out["view"]


def test_an_older_stored_view_without_a_grade_reads_as_off():
    from app_api import convert
    old = {"status": "answered", "reason": "", "blocks": [], "answer_text": "x", "sources_list": [], "sources": [], "units": [], "footer": ""}
    msg = convert.assistant_message(old, id="c:1", created=0)
    assert msg["grade"] == "off" and msg["grade_note"] == ""


def test_the_message_contract_carries_grade_and_note():
    from app_api import convert
    gw = gateway(verdict())
    view = service.ask_for_student("walls?", "", True, None, runtime=runtime(gw), ctx=EMPTY)["view"]
    msg = convert.assistant_message(view, id="c:1", created=0)
    assert msg["grade"] == "checked" and msg["grade_note"]


# ---- progress and telemetry ---------------------------------------------------------------------------------------------------
def test_the_progress_reaches_the_verifying_stage_only_when_grading_runs(monkeypatch):
    seen = []
    with stagetime.use(stagetime.Recorder(on_phase=seen.append)):
        ask(gateway(verdict()))
    assert "verifying" in seen and seen.index("verifying") > seen.index("writing")
    seen.clear()
    monkeypatch.setenv("GRADER_MODE", "off")
    with stagetime.use(stagetime.Recorder(on_phase=seen.append)):
        ask(gateway(verdict()))
    assert "verifying" not in seen


def test_the_progress_endpoint_accepts_the_new_stage_word():
    from app_api.routers.ask import Progress
    p = Progress()
    p.start("rid", "owner")
    for stage in ("reading", "writing", "checking", "verifying", "done"):
        p.move("rid", stage)
        assert p.get("rid", "owner") == stage
    p.move("rid", "checking")                              # never backwards
    assert p.get("rid", "owner") == "done"


def test_the_usage_log_records_the_grade_without_extra_text():
    ask(gateway(verdict()), request_id="r")
    [e] = [e for e in usage.read_log() if e.get("kind") == "chat_answer"]
    assert e["grade"] == "checked" and e["grader_regens"] == 0 and e["grader_cache_hit"] is False and isinstance(e["grader_ms"], int)


def test_grade_meta_counts_regenerations_and_cache_hits():
    gw = gateway(verdict("fix", claims=BAD_CLAIM), verdict("pass"), answers=[reply(ANSWER), reply(REWRITE)])
    out = service.ask_for_student("walls?", "", True, None, runtime=runtime(gw), ctx=EMPTY)
    assert out["grade_meta"]["regens"] == 1 and out["grade_meta"]["calls"] == 2 and out["grade_meta"]["grade"] == "checked"
    gw2 = gateway(verdict(), verdict())
    ask(gw2)
    again = service.ask_for_student("walls?", "", True, None, runtime=runtime(gw2), ctx=EMPTY)
    assert again["grade_meta"]["cache_hit"] is True and again["grade_meta"]["calls"] == 0


def test_the_request_log_fields_are_numbers_and_a_grade_word_never_text():
    from app_api import requestlog
    assert requestlog.grade_fields({"grade": "checked", "regens": 1, "latency_ms": 840, "cache_hit": False, "calls": 2, "question": "secret"}) == {
        "grade": "checked", "grade_regens": 1, "grader_ms": 840, "grader_cache_hit": False}
    assert requestlog.grade_fields(None) == {} and requestlog.grade_fields({"grade": "weird"}) == {}


def test_grade_counts_for_the_stats_endpoint():
    from app_api.routers import admin
    entries = [{"status": "answered", "grade": "checked"}, {"status": "answered", "grade": "checked"}, {"status": "answered", "grade": "unverified"},
               {"status": "answered"}, {"status": "not_found"}, {"status": "not_found", "grade": "not_supported"}]
    assert admin.grade_counts(entries) == {"checked": 2, "not_supported": 1, "unverified": 1, "off": 1}


# ---- the API: ask, review queue, stats, request log ---------------------------------------------------------------------------
from tests.test_api import HAND, NOTE_TEXT, NotesSearcher, ask as api_ask, client, login, prof, stud, world      # noqa: E402,F401  (fixtures)
from tests.test_service import chunk as _chunk                                                              # noqa: E402

HAND_CITE = f"[{HAND} > Walls]"
HAND_ANSWER = reply(f"The median nerve passes through the carpal tunnel. {HAND_CITE}\n{CLOSING}")


def use_gateway(world, *grades):
    gw = Gateway(answers=[HAND_ANSWER], grades=list(grades) or [verdict()])
    world.state.runtime = service.Runtime(searcher=NotesSearcher([_chunk(NOTE_TEXT, lecture=HAND)]), next_of={}, client=gw, model=ANSWER_MODEL)
    return gw


def test_ask_returns_the_grade_and_the_request_log_has_no_question_text(world, stud, caplog, monkeypatch):
    from app_api import startup
    monkeypatch.setattr(startup, "configure_logging", lambda: None)
    logging.getLogger("anatovision").propagate = True
    caplog.set_level(logging.INFO, logger="anatovision.request")
    use_gateway(world)
    r = api_ask(stud, "What passes through the carpal tunnel? (secret-question-text)")
    assert r.status_code == 200
    body = r.json()
    assert body["grade"] == "checked" and body["grade_note"]
    line = next(json.loads(rec.getMessage()) for rec in caplog.records if '"/api/ask"' in rec.getMessage())
    assert line["grade"] == "checked" and line["grade_regens"] == 0 and line["grader_cache_hit"] is False and line["grader_ms"] >= 0
    assert "secret-question-text" not in "".join(rec.getMessage() for rec in caplog.records)


def test_the_client_request_id_dedupes_the_queue_entry_across_retries(world, stud):
    use_gateway(world, verdict("fail", claims=BAD_CLAIM))
    cid = stud.post("/api/chats").json()["id"]
    for _ in range(2):
        r = stud.post("/api/ask", json={"chat_id": cid, "question": "carpal tunnel?", "length": "brief", "request_id": "client-req-0001"})
        assert r.status_code == 200 and r.json()["grade"] == "not_supported"
    assert len(flags()) == 1


def test_the_professor_sees_the_answer_check_with_the_full_grader_json(world, stud, client):
    use_gateway(world, verdict("fail", claims=BAD_CLAIM))
    api_ask(stud, "carpal tunnel?")
    login(client, "prof")
    items = client.get("/api/admin/review?type=answer_check").json()["items"]
    assert len(items) == 1 and items[0]["type"] == "answer_check" and items[0]["status"] == "open"
    g = items[0]["grader"]
    assert g["grader"][0]["overall"] == "fail" and g["grader_model"] == GRADER_MODEL and g["prompt_version"] == "g1" and g["cited_ids"]
    assert "Answer check" in items[0]["ai_note"] and items[0]["original_text"].startswith("The median nerve")
    assert client.get("/api/admin/review").json()["total"] >= 1
    assert client.post(f"/api/admin/review/{items[0]['id']}", json={"action": "dismiss"}).json() == {"ok": True}
    assert client.get("/api/admin/review?type=answer_check").json()["items"][0]["status"] == "dismissed"
    assert client.post(f"/api/admin/review/{items[0]['id']}", json={"action": "dismiss"}).status_code == 409
    assert client.post(f"/api/admin/review/{items[0]['id']}", json={"action": "verify", "fix_text": "x"}).status_code == 422


def test_a_student_cannot_read_the_review_queue(world, stud):
    use_gateway(world, verdict("fail", claims=BAD_CLAIM))
    api_ask(stud, "carpal tunnel?")
    assert stud.get("/api/admin/review?type=answer_check").status_code == 403
    assert stud.get("/api/admin/stats").status_code == 403


def test_the_stats_endpoint_counts_grades_of_the_last_seven_days(world, stud, client):
    use_gateway(world, verdict(), verdict("fail", claims=BAD_CLAIM), APITimeoutError("Request timed out."))
    for q in ("one?", "two?", "three?"):
        api_ask(stud, q)
    login(client, "prof")
    counts = client.get("/api/admin/stats").json()["grade_counts_7d"]
    assert counts == {"checked": 1, "not_supported": 1, "unverified": 1, "off": 0}


def test_block_mode_over_the_api_shows_the_closest_passages_as_sources(world, stud, monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "block")
    use_gateway(world, verdict("fail", claims=BAD_CLAIM))
    body = api_ask(stud, "carpal tunnel?").json()
    assert body["kind"] == "not_covered" and body["grade"] == "not_supported" and service.NOT_FOUND_MSG in body["markdown"]
    assert body["sources"] and "closest passages" in body["markdown"] and "roof" not in body["markdown"]


def test_the_chat_history_keeps_the_grade_of_a_stored_answer(world, stud):
    use_gateway(world, verdict())
    cid = stud.post("/api/chats").json()["id"]
    stud.post("/api/ask", json={"chat_id": cid, "question": "carpal tunnel?", "length": "brief"})
    msgs = stud.get(f"/api/chats/{cid}").json()["messages"]
    assert msgs[-1]["grade"] == "checked" and msgs[-1]["grade_note"]


# ---- item 7: the other judges --------------------------------------------------------------------------------------------------
from src.modes import guide_slides as GS                                                    # noqa: E402
from tests.test_slide_guide import deck                                                      # noqa: E402

ENTRY = {"file": "x.pptx", "class_label": "Class 17", "display_name": "Class 17"}
JUDGE_REPLY = {"match": "yes", "feedback": "You found it."}


def judge_session(gw, main_model="main-model", **kw):
    s = GS.SlideGuideSession.open(gw, main_model, ENTRY, slides=deck(), **kw)
    s.goto(1)
    return s


def test_the_guide_judge_uses_the_grader_model_by_default():
    gw = Gateway(grades=[JUDGE_REPLY])
    judge_session(gw).assess("I opened the capsule and saw the ligaments.")
    assert [c["model"] for c in gw.of("grader")] == [GRADER_MODEL] and gw.of("answer") == []


def test_guide_judge_model_overrides_and_main_keeps_the_old_model(monkeypatch):
    monkeypatch.setenv("GUIDE_JUDGE_MODEL", "other/judge-2")
    gw = Gateway(answers=[JUDGE_REPLY], grades=[JUDGE_REPLY])
    judge_session(gw).assess("I opened the capsule.")
    assert gw.calls[0]["model"] == "other/judge-2"
    monkeypatch.setenv("GUIDE_JUDGE_MODEL", "main")
    gw = Gateway(answers=[JUDGE_REPLY], grades=[JUDGE_REPLY])
    judge_session(gw, main_model=ANSWER_MODEL).assess("I opened the capsule.")
    assert gw.calls[0]["model"] == ANSWER_MODEL


def test_the_guide_judge_still_judges_only_against_the_station_text():
    gw = Gateway(grades=[JUDGE_REPLY])
    judge_session(gw).assess("I opened the capsule.")
    user = gw.calls[0]["messages"][1]["content"]
    assert "<station_text>" in user and "posterior wall of the joint capsule" in user


def test_production_refuses_a_guide_judge_that_is_not_a_bullsai_model(monkeypatch):
    from app_api import startup
    monkeypatch.setenv("GUIDE_JUDGE_MODEL", "claude-sonnet-5-5")
    assert any("GUIDE_JUDGE_MODEL" in p for p in startup.grader_problems())
    monkeypatch.setenv("GUIDE_JUDGE_MODEL", "main")
    assert startup.grader_problems() == []


def run_default_fact_check(monkeypatch, models_seen):
    from src import notes_manager as NM
    from src.audit import factcheck as FC
    issue = {"type": "factual", "verification": {"verdict": "confirmed"}, "severity": "high", "claim_quote": "q"}
    monkeypatch.setattr(NM, "live", lambda: {"openstax": "x"})
    monkeypatch.setattr(llm, "make_client", lambda: object())
    monkeypatch.setattr(llm, "default_model", lambda: "main-model")
    monkeypatch.setattr(FC, "load_jsonl", lambda p: [])
    monkeypatch.setattr(FC, "Retriever", lambda rows: None)
    monkeypatch.setattr(FC, "check_section", lambda client, r, model, effort, s, refresh: (models_seen.append(("check", model)), {"issues": [dict(issue)], "note": s})[1])
    monkeypatch.setattr(FC, "verify_issue", lambda client, model, effort, i, note, refresh: models_seen.append(("verify", model)))
    monkeypatch.setattr(FC, "apply_severity_rules", lambda i: None)
    monkeypatch.setattr(FC, "tier", lambda i: "likely_factual")
    return NM.default_fact_check([{"text_clean": "x" * 60}])


def test_the_notes_fact_check_verifies_on_the_verifier_model_and_checks_on_the_main_model(monkeypatch):
    monkeypatch.setenv("BULLSAI_VERIFIER_MODEL", "vendor/verifier-9")
    monkeypatch.setenv("NOTES_VERIFY_MODEL", "")
    seen = []
    assert len(run_default_fact_check(monkeypatch, seen)) == 1
    assert ("check", "main-model") in seen and ("verify", "vendor/verifier-9") in seen


def test_the_verify_pass_defaults_to_gpt_oss_and_main_restores_the_old_behaviour(monkeypatch):
    monkeypatch.setenv("BULLSAI_VERIFIER_MODEL", "")
    monkeypatch.setenv("NOTES_VERIFY_MODEL", "")
    seen = []
    run_default_fact_check(monkeypatch, seen)
    assert ("verify", "openai/gpt-oss-120b") in seen
    monkeypatch.setenv("NOTES_VERIFY_MODEL", "main")
    seen = []
    run_default_fact_check(monkeypatch, seen)
    assert ("verify", "main-model") in seen


STATION = {"title": "The capsule", "cite": "Dissection Guide, Class 17, slide 2", "steps": ["Open the capsule.", "Identify the ligaments."]}
NOTES = [{"label": "Notes · Lecture 5", "text": "The capsule holds the ligaments.", "breadcrumb": "Lecture 5 > Capsule", "lecture": "Lecture 5"}]


def explain_grade(gw, text="You open the capsule, then find the ligaments."):
    from src import guide_explain as GE
    return GE.grade_explanation(gw, STATION, NOTES, text, "req-explain-1", "m")


def test_a_guide_explanation_that_passes_is_checked_and_asks_about_step_order():
    gw = gateway(verdict("pass", guide_step_order_ok=True))
    out = explain_grade(gw)
    assert out["grade"] == "checked" and flags() == []
    user = gw.of("grader")[0]["messages"][1]["content"]
    assert "<guide_steps>" in user and "1. Open the capsule." in user and 'id="G1"' in user and 'id="N1"' in user


def test_a_guide_explanation_with_the_steps_in_the_wrong_order_is_labelled_and_queued_never_blocked(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "block")                           # still label only
    out = explain_grade(gateway(verdict("pass", guide_step_order_ok=False)))
    assert out["grade"] == "not_supported" and out["grade_note"]
    [f] = flags()
    assert f["reason"] == "step_order" and f["source"] == "guide_explain" and f["grader"][0]["guide_step_order_ok"] is False


def test_a_failed_guide_explanation_is_labelled_and_queued_once_per_request():
    gw = gateway(verdict("fail", claims=BAD_CLAIM))
    assert explain_grade(gw)["grade"] == "not_supported"
    explain_grade(gw, "A different explanation.")                         # same request id: no second entry
    assert len(flags()) == 1


def test_a_guide_explanation_the_grader_cannot_check_is_unverified():
    out = explain_grade(gateway(APITimeoutError("Request timed out.")))
    assert out["grade"] == "unverified" and flags()[0]["reason"] == "error"


def test_guide_explanations_are_not_graded_when_grading_is_off(monkeypatch):
    monkeypatch.setenv("GRADER_MODE", "off")
    gw = gateway(verdict())
    assert explain_grade(gw) == {"grade": "off", "grade_note": ""} and gw.calls == []


from tests.test_guide_images import G17, api, imgs, login as guide_login, stations as guide_stations          # noqa: E402,F401  (fixtures)


def test_the_explain_endpoint_returns_the_grade_and_queues_a_problem(api, monkeypatch):
    from src import guide_explain as GE
    from tests.test_service import FakeClient

    class Searcher:
        chunks = []

        def search(self, query, k=5, allowed_lectures=None, rerank=True):
            from src.retrieval.search import SearchResult
            return SearchResult(query, False, [], 0.0, "")
    replies = {GRADER_MODEL: verdict("fail", claims=BAD_CLAIM)}
    monkeypatch.setattr(llm, "complete_json", lambda client, system, messages, max_tokens, schema, model=None, temperature=None:
                        (replies.get(model, {"explanation": "You open the area so you can see the structures."}), {"input_tokens": 1, "output_tokens": 1}))
    api.app.state.runtime = service.Runtime(searcher=Searcher(), next_of={}, client=FakeClient(""), model="m")
    st = next(s for s in guide_stations(G17) if s["steps"] and not s["image_only"])
    guide_login(api, "s17")
    r = api.post(f"/api/guides/{G17}/stations/{st['n'] - 1}/explain", json={})
    assert r.status_code == 200 and r.json()["text"].startswith("You open") and r.json()["grade"] == "not_supported" and r.json()["grade_note"]
    assert [f["source"] for f in flags()] == ["guide_explain"] and flags()[0]["reason"] == "fail"
    assert "gpt-oss" not in json.dumps(r.json()) and "claims" not in r.json()
    from app_api.schemas import ExplainOut
    assert ExplainOut(text="t", label="l", sources=[]).grade == "off"


def test_the_quiz_cannot_fall_back_to_anthropic_in_production(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("QUIZ_LLM_PROVIDER", "anthropic")
    sentinel = object()
    rt = type("RT", (), {"client": sentinel, "model": "m"})()
    client, gen, ver, label = llm.quiz_backend(rt)
    assert client is sentinel and label == "BullsAI" and "claude" not in (gen + ver).lower()
    from app_api import startup
    monkeypatch.setenv("LLM_PROVIDER", "bullsai")
    monkeypatch.setenv("API_COOKIE_SECURE", "1")
    monkeypatch.setenv("ANATOVISION_DEMO", "0")
    assert any("QUIZ_LLM_PROVIDER" in p for p in startup.problems())      # and production refuses to start with it
