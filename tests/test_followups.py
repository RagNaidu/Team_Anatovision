"""Follow-ups keep their context for every kind of source (notes, OpenStax, web); unrelated questions are not merged; refusals stay refusals.
The model, the search and the web are faked (see tests/test_stage1.py)."""
import pytest

from src import service, web_fallback
from src import query as qry
from src.modes import qa
from tests.test_service import CLOSING, reply
from tests.test_stage1 import L5, P1, WEB_CITE, WEB_REPLY, ask, cite, note, ref, rt, web_on, web_runtime  # noqa: F401  (web_on is an autouse fixture)


def turn(question, answer, sources):
    return {"question": question, "answer": answer, "sources": sources}


def scope_inputs(runtime):
    """What each small helper call (rewrite, scope check) was asked, in order."""
    return [c["messages"][0]["content"] for c in runtime.client.helpers()]


NOTE = note("a", L5, "Boundaries", "The axilla has an apex, a base and four walls. The anterior wall is formed by the pectoral muscles.")
NOTES_REPLY = reply(f"The axilla has four walls {cite(NOTE)}.\n{CLOSING}")


def test_a_pronoun_follow_up_after_a_notes_answer_is_rewritten_for_search():
    history = [turn("What are the walls of the axilla?", "The axilla has four walls.", ["Boundaries"])]
    runtime = rt([NOTE], NOTES_REPLY, helper=("axilla anterior wall muscles",))
    res = ask(runtime, "what is its anterior wall made of?", history=history)
    assert res["followup"] == "rewritten" and res["search_query"] == "axilla anterior wall muscles"
    assert runtime.searcher.queries[0][0] == "axilla anterior wall muscles"
    assert "Sources used: Boundaries" in scope_inputs(runtime)[0]          # the rewrite saw what the last answer was built from
    assert res["status"] == "answered" and not res["web"]


def test_a_pronoun_follow_up_after_an_openstax_answer_is_rewritten_for_search():
    chunk = ref("r1", "The heart has four chambers: two atria and two ventricles.")
    history = [turn("What chambers does the heart have?", "It has four chambers.", ["OpenStax A&P 2e §1.2"])]
    answer = reply(f"The atria receive blood {cite(chunk)}.\n{CLOSING}")
    runtime = rt([chunk], answer, helper=("heart atria function",))
    res = ask(runtime, "what do the first two do?", history=history)
    assert res["followup"] == "rewritten" and runtime.searcher.queries[0][0] == "heart atria function"
    assert "OpenStax A&P 2e §1.2" in scope_inputs(runtime)[0]


def test_a_follow_up_after_a_web_answer_goes_notes_openstax_then_web_with_the_rewritten_query():
    history = [turn("What is the circle of Willis?", "It is an anastomosis at the base of the brain.", ["MeSH: Circle of Willis (NLM MeSH)"])]
    runtime, calls = web_runtime(helper=("circle of Willis arteries", "ANATOMY"))
    res = ask(runtime, "which arteries make it up?", history=history)
    assert runtime.searcher.queries[0][0] == "circle of Willis arteries"          # notes and OpenStax first, with the standalone query
    assert scope_inputs(runtime)[1] == "circle of Willis arteries"                # the anatomy check reads the standalone query, not "it"
    assert calls == ["circle of Willis arteries"] and res["status"] == "answered" and res["mode"] == "web"


def test_the_scope_check_no_longer_sees_a_bare_pronoun_follow_up():
    """The reported bug: 'Can you explain me more about it' was judged 'not anatomy' on its own and the web was never tried."""
    history = [turn("What is the Lisfranc ligament?", "It links the second metatarsal to the medial cuneiform.", ["Lisfranc ligament (Wikipedia)"])]
    runtime, calls = web_runtime(helper=("Lisfranc ligament", "ANATOMY"))
    res = ask(runtime, "Can you explain me more about it", history=history)
    assert scope_inputs(runtime)[1] == "Lisfranc ligament" and calls == ["Lisfranc ligament"] and res["mode"] == "web"


def test_explain_more_retrieves_more_and_reads_the_topic_not_the_word_detailed():
    history = [turn("What is the Lisfranc ligament?", "A ligament of the midfoot.", ["Lisfranc ligament (Wikipedia)"])]
    runtime, calls = web_runtime(helper=("Lisfranc ligament detailed explanation", "ANATOMY"))
    res = ask(runtime, "Can you explain me more about it", history=history)
    assert calls == ["Lisfranc ligament"]                                          # topic_only: no 'detailed explanation'
    assert runtime.searcher.queries[0][1] == qry.PROC_K                           # eight passages instead of five
    assert any(e["kind"] == "more_question" for e in res["events"])
    assert res["status"] == "answered"


def test_a_plain_follow_up_does_not_ask_for_more_passages():
    history = [turn("What are the walls of the axilla?", "Four walls.", ["Boundaries"])]
    runtime = rt([NOTE], NOTES_REPLY, helper=("axilla anterior wall",))
    ask(runtime, "what is its anterior wall?", history=history)
    assert runtime.searcher.queries[0][1] == 5


def test_a_long_self_contained_question_in_the_same_chat_is_not_rewritten_or_merged():
    history = [turn("What is the Lisfranc ligament?", "A ligament of the midfoot.", ["Lisfranc ligament (Wikipedia)"])]
    runtime = rt([NOTE], NOTES_REPLY, helper=())
    # no pronoun and more than eight words: no rewrite call at all
    assert not qry.looks_like_followup("Which muscles form the anterior wall of the axilla and insert on the humerus bone near the shoulder")
    res = ask(runtime, "Which muscles form the anterior wall of the axilla and insert on the humerus bone near the shoulder", history=history)
    assert res["followup"] == "unchanged" and res["search_query"] == res["question"] and runtime.client.helpers() == []


def test_an_unrelated_short_question_stays_unchanged_when_the_rewrite_says_so():
    history = [turn("What is the Lisfranc ligament?", "A ligament of the midfoot.", ["Lisfranc ligament (Wikipedia)"])]
    runtime = rt([NOTE], NOTES_REPLY, helper=("What are the walls of the axilla?",))
    res = ask(runtime, "What are the walls of the axilla?", history=history)
    assert res["followup"] == "unchanged" and runtime.searcher.queries[0][0] == "What are the walls of the axilla?"


def test_the_fallback_never_merges_a_new_question_but_does_for_a_follow_up():
    history = [turn("What is the Lisfranc ligament?", "x", [])]
    new_q = "Which muscles form the anterior wall of the axilla and insert on the humerus bone near the shoulder"
    assert qry.fallback_query(new_q, history) == new_q
    assert qry.fallback_query("explain more about it", history) == "What is the Lisfranc ligament? explain more about it"
    assert qry.fallback_query("why?", []) == "why?"


def test_when_the_rewrite_call_fails_a_follow_up_is_searched_with_both_questions():
    class Boom:
        def create(self, **kw):
            raise RuntimeError("gateway down")
    q, _u, how = qry.rewrite_query(Boom(), "explain more about it", [turn("What is the Lisfranc ligament?", "x", [])], "m")
    assert how == "fallback" and q == "What is the Lisfranc ligament? explain more about it"


def test_topic_only_drops_depth_words_and_never_returns_nothing():
    assert qry.topic_only("Lisfranc ligament detailed explanation") == "Lisfranc ligament"
    assert qry.topic_only("more detail") == "more detail"
    assert qry.is_more_question("Can you explain me more about it") and not qry.is_more_question("what is inside it?")


# ---- refusals stay refusals ---------------------------------------------------------------------------------------------

def test_a_follow_up_to_a_refused_question_has_no_context_and_stays_refused():
    msgs = [{"role": "user", "text": "Who won the 2018 World Cup?"}, {"role": "assistant", "result": {"status": "not_found", "answer_text": service.NOT_ANATOMY_MSG}}]
    assert qry.recent_turns(msgs) == []                                             # only ANSWERED turns are context
    runtime, calls = web_runtime(helper=("OTHER",))
    res = ask(runtime, "tell me more about it", history=qry.recent_turns(msgs))
    assert res["status"] == "not_found" and res["reason"] == "not_anatomy" and res["answer_text"] == service.NOT_ANATOMY_MSG and calls == []


def test_a_clinical_follow_up_after_an_answer_is_declined_and_never_searches_the_web():
    history = [turn("What is the Lisfranc ligament?", "A ligament of the midfoot.", ["Lisfranc ligament (Wikipedia)"])]
    runtime, calls = web_runtime(helper=("what medicine should I take for a Lisfranc ligament injury", "CLINICAL"))
    res = ask(runtime, "what medicine should I take for it?", history=history)
    assert res["status"] == "not_found" and res["reason"] == "clinical_advice" and calls == []


# ---- the refusal says where it looked -----------------------------------------------------------------------------------

def test_the_refusal_names_wikipedia_when_the_web_was_tried():
    runtime = rt([ref("r", "heart")], reply("x"), ["ANATOMY"], web=lambda q: web_fallback.WebResult(passages=[], seconds=0.5), found=False, cosine=0.3)
    res = ask(runtime, "What is the Lisfranc ligament?")
    assert res["status"] == "not_found"
    assert res["answer_text"] == "I couldn't find that in Dr. Inglis's lecture notes, the OpenStax textbook or Wikipedia, so I won't answer it from memory."


def test_the_refusal_keeps_the_old_text_when_the_web_is_off(monkeypatch):
    monkeypatch.setenv("WEB_FALLBACK", "off")
    runtime, calls = web_runtime()
    res = ask(runtime, "What is the circle of Willis?")
    assert calls == [] and res["answer_text"] == service.NOT_FOUND_MSG


def test_the_refusal_keeps_the_old_text_when_the_web_was_not_tried_for_a_non_anatomy_question():
    runtime, calls = web_runtime(helper=("OTHER",))
    res = ask(runtime, "Who won the 2018 World Cup?")
    assert calls == [] and res["answer_text"] == service.NOT_ANATOMY_MSG


def test_the_refusal_names_the_nlm_sources_when_wikipedia_is_switched_off(monkeypatch):
    monkeypatch.setenv("WEB_ALLOW_WIKIPEDIA", "off")
    assert "the NLM sources" in service.not_found_message(True) and "Wikipedia" not in service.not_found_message(True)
    assert service.not_found_message(False) == service.NOT_FOUND_MSG
