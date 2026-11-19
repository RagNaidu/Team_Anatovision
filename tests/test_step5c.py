"""Step 5C: fewer unnecessary rewrites. Program notices are never graded, the queue text says what really happened, and the answer prompt forbids
uncited framing openers. Faked gateway only."""
import pytest

from app_api.routers import admin
from src import answer_cache, grader, service
from src.modes import qa
from tests.grader_fakes import BAD_CLAIM, GRADER_MODEL, ANSWER_MODEL, Gateway, verdict
from tests.test_grader import ANSWER, CLOSING, CITE, REWRITE, ask, flags, gateway, settings  # noqa: F401  (settings is an autouse fixture)
from tests.test_service import EMPTY, FakeSearcher, chunk, reply

NOTICES = [qa.BRIEF_CLOSING, qa.LIST_NOTE, qa.NEUTRAL_REVIEW, "Dr. Inglis is reviewing this line.", "(flagged for review, see fact-check)"]


# ---- 3. notices are stripped before grading ---------------------------------------------------------------------------------
def test_strip_removes_each_program_notice_and_keeps_the_claims():
    raw = (f"The walls are six. {CITE}\n- The roof is bone (flagged for review, see fact-check) {CITE}\n"
           f"Dr. Inglis is reviewing this line. Check with him before relying on it. {CITE}\n{qa.LIST_NOTE}\n{qa.BRIEF_CLOSING}")
    out = qa.strip_program_notices(raw)
    assert out == f"The walls are six. {CITE}\n- The roof is bone {CITE}"
    for n in NOTICES:
        assert n not in out


def test_strip_drops_a_line_that_is_only_a_notice_and_its_cite_but_keeps_text_around_it():
    assert qa.strip_program_notices(f"- Dr. Inglis is reviewing this line. {CITE}\nA fact. {CITE}") == f"A fact. {CITE}"
    assert qa.strip_program_notices(f"A fact. Dr. Inglis is reviewing this line. {CITE}") == "A fact."
    assert qa.strip_program_notices(f"Dr. Inglis is reviewing this line.\n{qa.BRIEF_CLOSING}") == f"Dr. Inglis is reviewing this line.\n{qa.BRIEF_CLOSING}"   # nothing else: original kept
    assert qa.strip_program_notices("") == ""


def test_the_grader_never_sees_a_program_notice():
    answer = (f"The walls are six. {CITE}\nDr. Inglis is reviewing this line. Check with him before relying on it. {CITE}\n"
              f"{qa.LIST_NOTE}\n{CLOSING}")
    gw = gateway(verdict(), answers=[reply(answer)])
    ask(gw)
    sent = gw.of("grader")[0]["messages"][1]["content"]
    assert "The walls are six." in sent
    for n in ("reviewing this line", "may be incomplete", "Ask for more detail"):
        assert n not in sent


def test_the_student_still_sees_the_full_answer_text():
    answer = f"The walls are six. {CITE}\n{qa.LIST_NOTE}\n{CLOSING}"
    res = ask(gateway(verdict(), answers=[reply(answer)]))
    assert res["grade"] == "checked" and "may be incomplete" in res["answer_text"] and "Ask for more detail" in res["answer_text"]


def test_the_grader_prompt_is_unchanged_so_rule_4_is_not_weakened():
    assert grader.prompt_version() == "g1" and "adds detail beyond them" in grader.PROMPT


# ---- 4. the queue text says what happened -------------------------------------------------------------------------------------
@pytest.mark.parametrize("grades,reason,grade", [
    ((verdict("fix", claims=BAD_CLAIM), verdict("pass")), "rewritten_ok", "checked"),
    ((verdict("fix", claims=BAD_CLAIM), verdict("fix", claims=BAD_CLAIM)), "rewritten_not_fixed", "not_supported"),
    ((verdict("fix", claims=BAD_CLAIM), verdict("fail", claims=BAD_CLAIM)), "rewritten_not_fixed", "not_supported"),
    ((verdict("fail", claims=BAD_CLAIM),), "fail", "not_supported"),
])
def test_queue_reason_per_outcome(grades, reason, grade):
    res = ask(gateway(*grades, answers=[reply(ANSWER), reply(REWRITE)]), request_id="r1")
    assert res["grade"] == grade
    [f] = flags()
    assert f["reason"] == reason


def test_a_fix_without_a_rewrite_keeps_reason_fix(monkeypatch):
    monkeypatch.setenv("GRADER_MAX_REGEN", "0")
    ask(gateway(verdict("fix", claims=BAD_CLAIM)), request_id="r-norewrite")
    assert flags()[-1]["reason"] == "fix"


def test_the_professor_text_matches_the_outcome():
    f = {"reason": "rewritten_ok", "grade": "checked", "question": "q", "answer": "a", "regenerated_answer": "b"}
    assert "rewrite passed" in admin.check_item(1, f)["ai_note"] and "still not a pass" not in admin.check_item(1, f)["ai_note"]
    assert "still not a pass" in admin.check_item(1, {**f, "reason": "rewritten_not_fixed", "grade": "not_supported"})["ai_note"]
    assert "not recorded" in admin.check_item(1, {**f, "reason": "regenerated"})["ai_note"]          # an entry written before this step
    assert "unsupported sentence" in admin.check_item(1, {**f, "reason": "fix", "regenerated_answer": ""})["ai_note"]


# ---- 1. + 2. the answer prompt and the rewrite instruction -------------------------------------------------------------
@pytest.mark.parametrize("text", [qa.SYSTEM_PROMPT, qa.FORMAT_BRIEF, qa.FORMAT_LONG, qa.system_prompt(True, "student", False, False, "normal", True)])
def test_every_answer_prompt_carries_the_opening_rule(text):
    assert "ANY opening sentence must end with the citation" in text and "no \"The steps are found in the dissection guide\"" in text
    assert "never combine facts from different passages in one bullet" in text


def test_the_procedural_rule_starts_with_a_step_not_a_framing_line():
    assert "Start directly with step 1" in qa.PROC_RULE and "where the steps come from, then" not in qa.PROC_RULE
    assert "never a line that only says where the steps come from" in qa.PROC_RULE


def test_the_brief_format_cites_the_opener_and_merges_only_within_one_passage():
    assert "one real sentence that ends with its citation" in qa.FORMAT_BRIEF and "SAME passage" in qa.FORMAT_BRIEF
    assert "Never drop an item" in qa.LIST_RULE                              # the older list rule is still there


def test_the_rewrite_instruction_removes_an_uncited_opener():
    msg = qa.GRADER_FEEDBACK.format(feedback="The first sentence is uncited.")
    assert "REMOVE that sentence" in msg and "never rephrase it into another uncited framing line" in msg
    assert "do not add anything the sources do not say" in msg                # the older text is kept


# ---- answer cache key ---------------------------------------------------------------------------------------------------------
def test_the_answer_cache_key_changes_with_the_answer_prompt_version(monkeypatch):
    monkeypatch.setenv("ANSWER_CACHE", "on")
    keys = []
    real = answer_cache.make_key
    monkeypatch.setattr(answer_cache, "make_key", lambda **kw: keys.append(real(**kw)) or keys[-1])
    for v in ("a2", "a3"):
        monkeypatch.setattr(qa, "ANSWER_PROMPT_VERSION", v)
        service.ask("walls?", "", True, None, ctx=EMPTY, runtime=service.Runtime(searcher=FakeSearcher([chunk()]), next_of={}, client=gateway(verdict()),
                                                                                    model=ANSWER_MODEL), request_id="k" + v)
    assert len(keys) == 2 and keys[0] != keys[1] and qa.ANSWER_PROMPT_VERSION == "a3"


def test_the_answer_prompt_version_is_bumped():
    assert qa.ANSWER_PROMPT_VERSION == "a2"
