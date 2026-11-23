"""The UI-facing layer over the existing code: structured results, no printing, no input().

ask(question, body_type, brief, allowed_lectures, runtime=...) -> dict
    status          answered | not_found | out_of_scope | access_limited | capped | error
    answer_text     what to show (markdown)
    units, citations  the answer split into sentences with numbered citation chips (see src/citations.py)
    retrieved_chunks  [{breadcrumb, source_type, text, score, cosine, cite, ...}]  empty for not_found / out_of_scope
    events          REAL pipeline events recorded by the code as each step ran (search, thresholds, fact-check lookup,
                    verified-fix lookup, model call, output guards, citation check). Nothing is reconstructed afterwards.
    tokens, cost, flags_hit, verified_fix_used, basis, notes

`ask()` returns the FULL (instructor-side) result. Students never receive it: `ask_for_student()` hands the student views only
`src/student_view.build(...)` plus the cost/tokens the app needs for its own bookkeeping.

Access control lives in the search (qa.answer_question -> Searcher.search(allowed_lectures=...)): notes of lectures the
user may not use never reach this function's caller or the model. audience="student" also strips fact-check detail
(verifier reasons, original wording, severity) from flags_hit; "professor" keeps it.
"""
import functools
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from src import answer_cache
from src import citations as cit
from src import gateway
from src import grader
from src import llm
from src import query as qry
from src import sources as src_kinds
from src import stagetime as stg
from src import term_lookup, web_fallback, web_sources
from src import student_view
from src import usage as usage_log
from src import verified
from src.modes import qa
from src.retrieval.search import Hit, Searcher

ROOT = Path(__file__).resolve().parents[1]
MAX_QUESTION_CHARS = 600
CAP_MSG = ("This session has reached its spending cap, so I have stopped calling the model. "
           "Ask your instructor to raise the cap, or start a new session.")
NOT_FOUND_MSG = ("I couldn't find that in Dr. Inglis's lecture notes or in the OpenStax textbook, so I won't answer it "
                 "from memory.")
NOT_FOUND_WEB_MSG = ("I couldn't find that in Dr. Inglis's lecture notes, the OpenStax textbook or {web}, so I won't answer it "
                     "from memory.")
NOT_ANATOMY_MSG = ("That doesn't look like a question about anatomy or the lab, so I can't help with it here. "
                   "Ask about a structure, a region or a step from the lectures.")
CLINICAL_MSG = ("This tool covers structure and function from the course material, not clinical advice such as treatment, "
                "medication or diagnosis, so it can't answer that here.")
WEB_LABEL = "From the web, not in Dr. Inglis's notes or OpenStax. Check with your instructor."
WIKI_LABEL = "From Wikipedia, not in Dr. Inglis's notes or OpenStax. Check with your instructor."
MAX_ACCESS_TITLES = 2
MORE_PASSAGES = 5      # web passages for a "tell me more" follow-up (an ordinary web answer gets 3)


def not_found_message(web_tried):
    """The "couldn't find it" text. When the web tier was tried too it says so (Wikipedia, or the NLM sources when Wikipedia is off); with the web off or not
    tried it keeps the old text."""
    if not web_tried:
        return NOT_FOUND_MSG
    ids = {x["id"] for x in web_sources.enabled_sites()}
    web = "Wikipedia" if "wikipedia" in ids else "the NLM sources" if ids & {"mesh", "medlineplus"} else ""
    return NOT_FOUND_WEB_MSG.format(web=web) if web else NOT_FOUND_MSG


def access_message(titles):
    """The student's grant does not include the lecture the answer would come from. Names it (title only)."""
    names = " or ".join(titles[:MAX_ACCESS_TITLES]) if titles else "the lecture it is in"
    return f"The notes for this are in {names}, which you don't have access to. Ask Dr. Inglis to open it for you."


def access_note(titles):
    """The short last line under an answer that was written without the student's own lecture."""
    names = " or ".join(t.split(" - ")[0] for t in titles[:MAX_ACCESS_TITLES]) if titles else "a lecture"
    return f"Dr. Inglis's notes for this are in {names}, which you don't have yet. Ask him to open it."


def too_long_message(n):
    return f"That question is {n:,} characters long. The limit is {MAX_QUESTION_CHARS}. Please shorten it and ask again."


@dataclass
class Runtime:
    searcher: object
    next_of: dict
    client: object
    model: str
    rewrite_model: str = ""          # small model for follow-up rewriting and the off-topic check ("" = src/query.py default)
    web_lookup: object = None        # tests replace this; None = src.web_fallback.lookup
    index_seen: int = -1             # the index version (app_state.db) this runtime's searcher was loaded from
    index_checked: float = 0.0       # when it was last compared (at most every INDEX_CHECK_SECONDS)
    searcher_factory: object = None  # tests replace this; None = Searcher() sharing the loaded embedding model


def build_runtime(warm=True):
    """Load the index, the embedding model and the API client once. The key is read from .env and never printed."""
    load_dotenv(ROOT / ".env")
    searcher = Searcher()
    if warm:
        searcher.search("warm up")           # loads the embedding model now, not on the first question
    try:
        from src import appstate
        seen = appstate.counter("index")
    except Exception:
        seen = -1
    return Runtime(searcher=searcher, next_of=qa.next_sections(searcher), client=llm.make_client(),
                   model=llm.default_model(), rewrite_model=llm.rewrite_model(), index_seen=seen, index_checked=time.monotonic())


INDEX_CHECK_SECONDS = 10.0
_reload_lock = threading.Lock()


def index_check_seconds():
    try:
        return float(os.environ.get("INDEX_CHECK_SECONDS") or INDEX_CHECK_SECONDS)
    except ValueError:
        return INDEX_CHECK_SECONDS


def reload_searcher(rt):
    """Load the CURRENT index (the pointer data/index names) into rt.searcher, keeping the loaded embedding model. The old searcher stays valid for questions
    already using it (it holds its own resolved paths)."""
    old = rt.searcher
    if rt.searcher_factory is not None:
        s = rt.searcher_factory()
    else:
        if not hasattr(old, "_model"):
            return False
        s = Searcher()
        s._model = old._model
    rt.searcher, rt.next_of = s, qa.next_sections(s)
    try:
        from app_api import catalog
        catalog._cache.clear()                          # the lecture list is read from the sections of the new version
    except Exception:
        pass
    return True


def maybe_reload_index(rt, now=None):
    """Called on a request (deps.runtime): at most every INDEX_CHECK_SECONDS compare the index version in app_state.db with the one this worker loaded and reload the
    searcher when it changed (a publish made by ANY worker). A reload is skipped, and tried again at the next check, while a staged copy is being worked on in this
    process (src/ingest/stage.py) or another thread is already reloading. -> True when it reloaded."""
    now = time.monotonic() if now is None else now
    if now - rt.index_checked < index_check_seconds():
        return False
    rt.index_checked = now
    try:
        from src import appstate
        version = appstate.counter("index")
    except Exception:
        return False
    if rt.index_seen == -1:                             # first look: whatever was loaded at startup is the current one
        rt.index_seen = version
        return False
    if version == rt.index_seen:
        return False
    from src.ingest import stage as ST
    if not _reload_lock.acquire(blocking=False):
        rt.index_checked = 0.0
        return False
    try:
        if ST.active():                                 # a staged copy is being worked on in this process: try again at the next check
            rt.index_checked = 0.0
            return False
        if reload_searcher(rt):
            rt.index_seen = version
            return True
    except Exception:                                   # a failed reload keeps the old searcher and is retried at the next check
        rt.index_checked = 0.0
    finally:
        _reload_lock.release()
    return False


def cost_for(usage, model):
    c = qa.cost_of(usage, model)
    return 0.0 if c is None else c


def _empty(question, status, text, events, **extra):
    return {"question": question, "status": status, "answer_text": text, "units": [], "citations": [],
            "n_unmatched": 0, "retrieved_chunks": [], "events": list(events),
            "tokens": {"input": 0, "output": 0}, "cost": 0.0, "flags_hit": [], "verified_fix_used": [],
            "basis": "not_covered", "notes": [], "access_limited": False, "grade": "off", "grade_note": "", **extra}


def _chunk_view(h, sid, marks, hit_texts):
    c = h.chunk
    return {"sid": sid, "id": c["id"], "breadcrumb": qa.plain(c["breadcrumb"]), "lecture": c["lecture"],
            "source_type": c["source_type"], "text": hit_texts.get(sid, c["text"]), "score": round(h.score, 4),
            "cosine": round(h.cosine, 3), "cite": qa.cite_for(c), "section_number": c.get("section_number", ""),
            "source_url": c.get("source_url", ""), "uploaded": c.get("uploaded", ""),
            "title": c.get("title", ""), "site": c.get("site", ""), "retrieved": c.get("retrieved", ""), "license": c.get("license", ""),
            "class_number": c.get("class_number", ""), "slide": c.get("slide", ""), "superseded": c.get("superseded", ""),
            "marks": [{"kind": k, "id": mid} for k, mid, s, obj in marks if s == sid]}


def _fix_view(fix, marker=""):
    return {"id": fix["id"], "marker": marker, "decision": fix["decision"], "by": fix["by"], "date": fix["date"],
            "correction": fix["correction"], "lecture": fix["lecture"], "breadcrumb": qa.plain(fix["breadcrumb"]),
            "citation": f"[{verified.citation(fix)}]"}


def _flag_views(out, audience):
    ans, views = out.get("answered_ids", {"review": [], "doubtful": []}), []
    for kind, mid, sid, obj in out["marks"]:
        label = {"review": "under_review", "doubtful": "doubtful"}.get(kind)
        if not label or mid not in ans.get(kind, []):
            continue
        view = {"kind": label, "id": mid, "breadcrumb": qa.plain(obj["breadcrumb"]), "statement": obj["issue"]}
        if audience == "professor":
            view.update(quote=obj["claim_quote"], severity=obj["severity"], confidence=obj.get("confidence"),
                        reason=obj.get("verification", {}).get("reason", ""))
        views.append(view)
    return views


def _add_usage(total, extra):
    return {k: total[k] + extra.get(k, 0) for k in total}


def _zero():
    return {"input_tokens": 0, "output_tokens": 0}


def web_chunk(p):
    """A fetched web passage as a chunk the answer pipeline can cite (see src/web_fallback.py)."""
    return {"id": p["id"], "source_type": "web", "priority": 4, "lecture": p["site"], "title": p["title"], "site": p["site"],
            "breadcrumb": f"Web > {p['site']} > {p['title']}", "section_path": [p["title"]], "text": p["text"],
            "source_url": p["url"], "retrieved": p["retrieved"], "license": p.get("license", ""), "section_number": "", "uploaded": ""}


def web_hits(passages):
    return [Hit(web_chunk(p), 1.0 - 0.01 * i, 0.0, 0.0, 0.0, None, None) for i, p in enumerate(passages)]


def is_term_question(dec):
    """A bare term (term lookup, or the ordinary answer to a term found in one place): the coverage check does not apply."""
    return dec.use in ("term", "term_if_missing")


def ask(question, body_type="", brief=True, allowed_lectures=None, *, user="", **kw):
    """The question clock (ASK_TOTAL_DEADLINE_S) starts here, and every gateway call below is counted for `user`. See _ask for the arguments."""
    with gateway.question_deadline(), gateway.use_user(user):
        return _ask(question, body_type, brief, allowed_lectures, user=user, **kw)


def _ask(question, body_type="", brief=True, allowed_lectures=None, *, runtime, ctx=None, audience="student",
         session_cost=0.0, cap=None, user="", log=True, history=None, instructor_detail=False, kind="chat_answer",
         as_user="", request_id=""):
    """The full result. audience picks the model's wording ("student": no fact-check detail in the answer text) and, with
    "professor" or instructor_detail=True, keeps the fact-check detail in flags_hit.
    history: earlier turns [{"question", "answer"}] (see src/query.py), used to understand follow-ups, never as a source.
    kind / as_user: how the question is logged (chat_answer | professor_preview; as_user = the student being previewed).
    request_id: the id of this request (the client's, else the server's): a grading problem is queued for the professor once per id.

    Source order: verified fix > notes + dissection guides > OpenStax > trusted web. A bare term ("apex") gets a TERM LOOKUP
    (the places it appears) instead of the 0.68 rule; the web is asked ONLY when every other source found nothing and the
    question is a clear anatomy question (never clinical advice, never off-topic)."""
    question = (question or "").strip()
    events = qa.EventLog()
    if not question:
        return _empty(question, "error", "Type a question first.", events)
    if len(question) > MAX_QUESTION_CHARS:
        return _empty(question, "error", too_long_message(len(question)), events, reason="too_long")
    if cap is not None and session_cost >= cap:
        events.add("cap", "Spending cap reached: no model call made", session_cost=round(session_cost, 4), cap=cap)
        return _empty(question, "capped", CAP_MSG, events)

    allowed = None if allowed_lectures is None else sorted(set(allowed_lectures))
    if allowed is not None:
        events.add("access", f"Search limited to {len(allowed)} lecture(s) this user may use", n_lectures=len(allowed))
    ctx = ctx if ctx is not None else qa.load_context()
    extra = _zero()          # small helper calls (follow-up rewrite, scope check) and answers that were replaced by a later tier
    rewrite_model = runtime.rewrite_model or runtime.model

    history = list(history or [])[-qry.MAX_TURNS:]
    search_query, how = question, "unchanged"
    if history:
        t0 = time.perf_counter()
        with stg.stage("rewrite", "searching"):
            search_query, u, how = qry.rewrite_query(runtime.client, question, history, rewrite_model)
        extra = _add_usage(extra, u)
        events.add("followup", "Follow-up resolved from the last turns before searching", how=how,
                   turns_used=len(history), search_query=search_query, seconds=round(time.perf_counter() - t0, 2))
    list_mode = qry.is_list_question(question)
    procedural = qry.is_procedural_question(search_query) and not list_mode
    explain = qry.is_explain_question(question) and not list_mode and not (qry.is_procedural_question(question) and procedural)
    if explain:
        procedural = False
    if explain:
        events.add("explain_question", "Plain-language request: answering with the concept only, not the lab steps")
    more = bool(history) and how != "unchanged" and qry.is_more_question(question)      # "explain more about it": a fuller read of the same topic, whatever the source
    k = qry.LIST_K if list_mode else qry.PROC_K if procedural else qry.PROC_K if more else None
    if more and not list_mode and not procedural:
        events.add("more_question", f"Follow-up asked for more: retrieving up to {qry.PROC_K} passages instead of 5", k=qry.PROC_K)
    if list_mode:
        events.add("list_question", f"List question: retrieving up to {qry.LIST_K} passages instead of 5", k=qry.LIST_K)
    if procedural:
        events.add("procedural_question", f"'How do I' question: retrieving up to {qry.PROC_K} passages and answering as ordered steps",
                   k=qry.PROC_K)

    dec = term_lookup.Decision()
    if not list_mode:
        with stg.stage("term_check", "searching"):
            dec = term_lookup.decide(runtime.searcher, search_query, allowed)
        if dec.n_groups or dec.use != "normal":
            events.add("term_check", "Short term: looked for the word itself in the notes, guides and textbook", use=dec.use,
                       n_places=dec.n_groups, words=dec.words, why=dec.why)

    cov = {}                    # what the coverage check did (see pre_answer)

    def pre_answer(result):
        """After retrieval, when the answer would rest on OpenStax alone (nothing from Dr. Inglis's notes or guides, nothing from the
        term lookup or a guide's steps): does the text answer every part? If parts are missing, fetch Wikipedia for them and hand the
        model both, plus the parts that may stay unanswered. -> (hits to use or None, gap lines)."""
        nonlocal extra
        hits_ = result.hits
        if not hits_ or any(h.chunk["source_type"] != "open_text" for h in hits_):
            return None, []
        if not (web_sources.web_fallback_on() and any(x["id"] == "wikipedia" for x in web_sources.enabled_sites())):
            return None, []
        t0 = time.perf_counter()
        with stg.stage("coverage_check", "reading"):
            covered, missing, u, sure = qry.coverage_check(runtime.client, search_query, [h.chunk["text"] for h in hits_], rewrite_model)
        extra = _add_usage(extra, u)
        cov.update(checked=True, covered=covered, missing=missing, seconds=0.0)
        events.add("coverage_check", "OpenStax-only answer: checked that the textbook text answers every part of the question",
                   covered=covered, missing=missing, sure=sure, seconds=round(time.perf_counter() - t0, 2))
        if covered:
            return None, []
        lookup = runtime.web_lookup or functools.partial(web_fallback.lookup, sources=("wikipedia",), loose=True)
        with stg.stage("web_lookup", "reading"):
            wr = lookup(search_query)
        events.add("web_lookup", "Wikipedia fetched for the parts the textbook does not answer", n_passages=len(wr.passages),
                   cached=wr.cached, seconds=wr.seconds, error=wr.error, sites=sorted({p["site"] for p in wr.passages}), missing=missing)
        cov.update(passages=wr.passages, web_seconds=wr.seconds)
        parts = "; ".join(missing)
        if wr.passages:
            return list(hits_) + web_hits(wr.passages), [
                f"The textbook passages do not answer: {parts}. A Wikipedia page is included for these parts: use it only for what it states, "
                "keep each source's own citation, and if neither source states a part, say so in one plain sentence."]
        return None, [f"No source I can use answers: {parts}. Say so in one plain sentence inside the answer and do not state those parts."]

    def call(mode="normal", forced=None, feedback=None, gaps=None):
        extra_kw = {} if mode == "normal" else {"forced_hits": forced, "mode": mode}
        if feedback is not None:                         # the one rewrite after the grader: the same passages and mode, no new search
            extra_kw = {"forced_hits": forced, "mode": mode, "feedback": feedback, "gaps_in": gaps}
        elif mode == "normal" and not procedural and not is_term_question(dec):
            extra_kw["pre_answer"] = pre_answer
        if grader.mode() != "off" and feedback is None:   # only a CHECKED answer is ever stored, so the cache is used only while grading is on
            extra_kw["use_cache"] = True
            extra_kw["grader_info"] = (grader.model(), grader.prompt_version())
        if procedural:
            extra_kw["procedural"] = True
        if explain:
            extra_kw["explain"] = True
        return qa.answer_question(runtime.searcher, runtime.client, runtime.model, question, body_type, ctx,
                                  runtime.next_of, brief=brief, events=events, allowed_lectures=allowed,
                                  search_query=search_query if search_query != question else None,
                                  history=history or None, k=k, list_mode=list_mode, audience=audience, **extra_kw)

    def failed(exc):
        if isinstance(exc, llm.QuotaExceeded):
            raise exc                                    # the API answers 503 {"error": "quota"}; it is not "could not answer just now"
        events.add("error", "The model call failed", error=type(exc).__name__)
        if isinstance(exc, llm.EmptyAnswer):
            return _empty(question, "error", llm.EMPTY_MESSAGE, events, reason="empty_answer")
        return _empty(question, "error", f"Sorry, I could not answer that just now ({type(exc).__name__}). "
                                         "Please try again.", events)

    mode = "term" if dec.use == "term" else "normal"
    try:
        out = call(mode, dec.hits if mode == "term" else None)
        if dec.use == "term_if_missing" and not out["result"].found:         # a lone place: only if the ordinary answer found nothing
            mode = "term"
            out = call("term", dec.hits)
    except (llm.LLMError, RuntimeError) as exc:
        return failed(exc)

    result = out["result"]
    hits = result.hits if result.found else []
    decline = out.get("decline_reason", "")
    declined = result.found and out["basis"] == "not_covered"
    has_notes = any(src_kinds.is_course(h.chunk) for h in hits)

    # Does the topic exist in notes this user may not open? (only asked when the allowed notes gave nothing to answer with)
    access_titles = []
    if allowed is not None and not has_notes and not (declined and decline in ("clinical_advice", "not_anatomy")):
        t0 = time.perf_counter()
        with stg.stage("access_check"):
            access_titles = list(runtime.searcher.outside_titles(search_query, allowed))      # local, title-only: no text, no reranker, no model
        events.add("access_check", "Checked, on this machine only, whether relevant notes exist outside the allowed lectures "
                   "(only lecture titles were kept; no text of them was read by a model or reranker)", outside_notes_found=bool(access_titles),
                   seconds=round(time.perf_counter() - t0, 2))
    access_limited = bool(access_titles)

    scope = {}

    def get_scope():
        nonlocal extra
        if not scope:
            with stg.stage("scope_check", "reading"):
                label, u, sure = qry.scope_check(runtime.client, search_query, rewrite_model)
            scope.update(label=label, sure=sure)
            extra = _add_usage(extra, u)
            events.add("topic_check", "Nothing relevant found: checked whether this is an anatomy question",
                       scope=label, is_anatomy=label == "anatomy", sure=sure)
        return scope

    # The web is the LAST tier: only when notes, guides and OpenStax found nothing (or the model found nothing usable in what
    # was found), nobody's access is the reason, and the question is clearly about anatomy.
    web_used = None
    web_tried = False
    nothing = (not result.found) or (declined and decline in ("", "not_in_sources"))
    if nothing and mode == "normal" and not access_limited and web_sources.web_fallback_on():
        sc = get_scope()
        if sc["label"] == "anatomy" and sc["sure"]:
            lookup = runtime.web_lookup or web_fallback.lookup
            web_tried = True
            with stg.stage("web_lookup", "reading"):
                web_q = qry.topic_only(search_query) if more else search_query         # a "more" follow-up: search for the topic, not for the word "detailed"
                wr = lookup(web_q)
                if more and runtime.web_lookup is None and any(x["id"] == "wikipedia" for x in web_sources.enabled_sites()):
                    deep = web_fallback.lookup_sections(web_q)
                    if deep.passages:                      # the intro and the best sections of the best page(s), up to MORE_PASSAGES
                        wr.passages, wr.cached, wr.seconds = deep.passages[:MORE_PASSAGES], deep.cached, round(wr.seconds + deep.seconds, 2)
                        events.add("web_more", "A follow-up asked for more: read more sections of the same page(s)", n_passages=len(wr.passages))
            events.add("web_lookup", "Trusted web sites searched (last tier: nothing else covered this)",
                       n_passages=len(wr.passages), cached=wr.cached, seconds=wr.seconds, error=wr.error,
                       sites=sorted({p["site"] for p in wr.passages}), keywords=wr.keywords)
            if wr.passages:
                try:
                    web_out = call("web", web_hits(wr.passages))
                except (llm.LLMError, RuntimeError):
                    web_out = None
                if web_out is not None:
                    covered = web_out["basis"] != "not_covered" and web_out["result"].found
                    events.add("web_answer", "Web passages used" if covered else "The web passages did not cover it: not covered",
                               covered=covered)
                    if covered:
                        extra = _add_usage(extra, out["usage"] or _zero())
                        out, result, mode, web_used = web_out, web_out["result"], "web", wr
                        hits, declined, decline = result.hits, False, ""
                    else:
                        extra = _add_usage(extra, web_out["usage"] or _zero())

    reason = ""
    if not result.found or declined:
        if access_limited:
            reason = "outside_access"
        elif declined and decline == "not_anatomy":
            reason = "not_anatomy"
        elif declined and decline == "clinical_advice":
            reason = "clinical_advice"
        elif declined and decline == "":
            reason = "declined"                       # the model declined without saying why: keep its own words
        elif declined:
            reason = "nothing_relevant"
        else:
            sc = get_scope()
            reason = {"anatomy": "nothing_relevant", "clinical_advice": "clinical_advice", "not_anatomy": "not_anatomy"}[sc["label"]]

    main_usage = out["usage"] or _zero()
    tokens = _add_usage(main_usage, extra)
    cost = cost_for(out["usage"], runtime.model) + cost_for(extra, rewrite_model)
    base = {"question": question, "tokens": {"input": tokens["input_tokens"], "output": tokens["output_tokens"]},
            "cost": cost, "basis": out.get("basis", "not_covered"), "notes": out["notes"], "access_limited": access_limited,
            "model": runtime.model, "reason": reason, "list_mode": list_mode, "search_query": search_query,
            "followup": how, "history_turns": len(history), "procedural": procedural, "n_retrieved": len(hits),
            "access_lectures": access_titles, "list_note_added": bool(out.get("list_note_added")),
            "mode": mode, "web": mode == "web" or bool(cov.get("passages")), "web_label": WEB_LABEL if mode == "web" else "",
            "web_urls": [p["url"] for p in web_used.passages] if web_used else [p["url"] for p in cov.get("passages", [])],
            "web_seconds": web_used.seconds if web_used else cov.get("web_seconds", 0.0), "coverage": dict(cov, passages=len(cov.get("passages", []))), "term_places": dec.n_groups if mode == "term" else 0,
            "tier": "none"}

    if not result.found or declined:
        status = "access_limited" if access_limited else "not_found" if not result.found else "out_of_scope"
        text = {"outside_access": access_message(access_titles), "not_anatomy": NOT_ANATOMY_MSG,
                "nothing_relevant": not_found_message(web_tried)}.get(reason, out["answer"])
        if reason == "clinical_advice" and not result.found:
            text = CLINICAL_MSG                          # nothing was retrieved, so the model never answered: our own words
        res = {**_empty(question, status, text, events), **base}
        res["events"] = list(events)
        _log(log, user, question, res, [], kind, as_user)
        return res

    def prepare(o, rewritten=False):
        """The citation step for one candidate answer `o`: the first answer, or the one rewritten after the grader."""
        marks_, sources_ = o["marks"], {f"S{n}": h for n, h in enumerate(o["result"].hits, 1)}
        chunks_ = [_chunk_view(h, sid, marks_, o["source_texts"]) for sid, h in sources_.items()]
        fixes_ = [_fix_view(fix, mid) for mid, fix in o["verified"]]
        vmarks_ = [_fix_view(obj, mid) for k_, mid, sid, obj in marks_ if k_ == "verified"]
        with stg.stage("citations", "checking"):
            parsed_ = cit.parse_answer(o["answer"], chunks_, fixes_)
        events.add("citation_check", ("Citations of the rewritten answer " if rewritten else "Citations ") + "checked against the retrieved passages",
                   n_citations=len(parsed_["citations"]), n_matched=len(parsed_["citations"]) - parsed_["n_unmatched"],
                   not_found=[c["cite"] for c in parsed_["citations"] if not c["matched"]])
        cited_ = [chunks_[c["chunk"]] for c in parsed_["citations"] if c["chunk"] is not None]
        return {"out": o, "marks": marks_, "chunks": chunks_, "fixes": fixes_, "verified_marks": vmarks_, "parsed": parsed_, "cited": cited_}

    prep = prepare(out)
    outcome = None
    gmode = grader.mode()
    if gmode != "off":
        def regen(feedback):
            """One rewrite with the grader's feedback. None when the model failed or the rewrite gave up (it is then not an answer to show)."""
            nonlocal extra
            try:
                o2 = call(mode, prep["out"]["result"].hits, feedback=feedback, gaps=prep["out"].get("gaps"))
            except (llm.LLMError, RuntimeError) as exc:
                events.add("grader_regen", "The answer could not be rewritten after the grader's feedback", error=type(exc).__name__)
                return None
            extra = _add_usage(extra, o2["usage"] or _zero())
            if not o2["result"].found or o2["basis"] == "not_covered" or not o2.get("answer"):
                events.add("grader_regen", "The rewrite gave up (not covered): the first answer stays", rewritten=False)
                return None
            events.add("grader_regen", "Answer rewritten once with the grader's feedback", rewritten=True)
            return prepare(o2, rewritten=True)

        with stg.stage("grader", "verifying"):
            outcome = grader.check(search_query, prep, client=runtime.client, mode_=gmode, prepare=_grade_inputs, regen=regen)
        for g in outcome.grades:
            extra = _add_usage(extra, g.usage)
        events.add("grader_check", "Answer checked against the passages it cites by a second model",
                   grade=outcome.grade, overall=[g.overall or g.error for g in outcome.grades], regens=outcome.regens, action=outcome.action,
                   model=grader.model(), prompt_version=grader.prompt_version(), cache_hit=outcome.cache_hit, ms=outcome.latency_ms, mode=gmode)
        if outcome.queue:
            _queue_for_professor(question, request_id, outcome, prep, runtime.model)
        if outcome.grade == "checked":
            asked = prep["out"].get("cache") or {}        # the key of the question as asked; the answer stored is the one that was checked (a rewrite too)
            shown = outcome.state["out"].get("cache") or {}
            if asked.get("key") and not asked.get("hit") and shown.get("raw"):
                answer_cache.put(asked["key"], shown["raw"])
        prep = outcome.state
        out = prep["out"]
    tokens = _add_usage(main_usage_of(out), extra)
    base["tokens"] = {"input": tokens["input_tokens"], "output": tokens["output_tokens"]}
    base["cost"] = cost_for(out["usage"], runtime.model) + cost_for(extra, rewrite_model)
    meta = _grade_meta(outcome)
    if outcome is not None and outcome.action == "replace":
        # block mode: the answer is not shown. The usual "couldn't find this" text, and the closest passages as links.
        res = {**_empty(question, "not_found", not_found_message(web_tried or mode == "web"), events), **base, "reason": "not_verified", "basis": "not_covered",
               "retrieved_chunks": prep["chunks"][:CLOSEST_PASSAGES], "notes": [], "grade": outcome.grade, "grade_note": outcome.note,
               "grade_meta": meta, "grader": [g.as_json() for g in outcome.grades]}
        res["events"] = list(events)
        _log(log, user, question, res, [], kind, as_user)
        return res

    parsed, chunks, fixes, cited = prep["parsed"], prep["chunks"], prep["fixes"], prep["cited"]
    if mode == "web":                                   # the label names the site the cited text came from
        base["web_label"] = WIKI_LABEL if any(c.get("site") == "Wikipedia" for c in cited) else WEB_LABEL
    base["tier"] = ("verified" if fixes else "term" if mode == "term" else src_kinds.tier_of(cited))
    res = {**base, "status": "access_limited" if access_limited else "answered", "answer_text": out["answer"],
           "access_notice": access_note(access_titles) if access_limited else "",
           "units": parsed["units"], "citations": parsed["citations"], "n_unmatched": parsed["n_unmatched"],
           "retrieved_chunks": chunks, "events": list(events),
           "flags_hit": _flag_views(out, "professor" if instructor_detail else audience), "verified_fix_used": fixes,
           "verified_marks": prep["verified_marks"], "grade": outcome.grade if outcome else "off",
           "grade_note": outcome.note if outcome else "", "grade_meta": meta,
           "grader": [g.as_json() for g in outcome.grades] if outcome else []}
    _log(log, user, question, res, [c["lecture"] for c in chunks if c["source_type"] in src_kinds.COURSE_TYPES and c["lecture"]],
         kind, as_user)
    return res


CLOSEST_PASSAGES = 3


def main_usage_of(out):
    return out["usage"] or _zero()


def _grade_inputs(prep):
    """What the grader sees for one candidate answer: its text, and ONLY the passages it cites (a verified correction counts as a passage),
    in retrieval order. -> (answer text, [{"id", "chunk_id", "cite", "text"}])."""
    chunks, fixes = prep["chunks"], prep["fixes"]
    by_chunk, by_fix = {}, {}
    for c in prep["parsed"]["citations"]:
        if c["kind"] == "verified" and c["fix"] is not None:
            by_fix.setdefault(c["fix"], c["cite"])
        elif c["chunk"] is not None:
            by_chunk.setdefault(c["chunk"], c["cite"])
    passages = [{"id": chunks[i]["sid"], "chunk_id": chunks[i]["id"], "cite": cite, "text": chunks[i]["text"]} for i, cite in sorted(by_chunk.items())]
    passages += [{"id": f"F{i + 1}", "chunk_id": fixes[i]["id"], "cite": cite, "text": fixes[i]["correction"]} for i, cite in sorted(by_fix.items())]
    return qa.strip_program_notices(prep["out"]["answer"]), passages          # the program's own notices are never graded as claims


def _grade_meta(outcome):
    """Numbers only (never text): what the request log and the usage log record about the grading of one answer."""
    if outcome is None:
        return {"grade": "off", "regens": 0, "latency_ms": 0, "cache_hit": False, "calls": 0}
    return {"grade": outcome.grade, "regens": outcome.regens, "latency_ms": outcome.latency_ms, "cache_hit": outcome.cache_hit, "calls": outcome.calls}


def _queue_for_professor(question, request_id, outcome, prep, answer_model):
    """A non-pass, a rewrite or a grader error goes to the professor's review queue (grader.queue): one entry per request id."""
    first_prep = outcome.original if outcome.original is not None else prep
    _, passages = _grade_inputs(first_prep)
    rewritten = outcome.regenerated["out"]["answer"] if outcome.regenerated else ""
    grader.queue(question, first_prep["out"]["answer"], passages, outcome.grades, outcome.grade, outcome.queue_reason, request_id, answer_model,
                 regenerated=rewritten)


def ask_for_student(question, body_type="", brief=True, allowed_lectures=None, *, runtime, keep_instructor=False, **kw):
    """ask() for a student session. -> {"view": student_view.build(...), "cost", "tokens", "instructor": full result | None}.

    The student views get only "view". The full result is returned in "instructor" only when keep_instructor is set (a
    professor previewing as a student); a real student session never keeps it."""
    raw = ask(question, body_type, brief, allowed_lectures, runtime=runtime, audience="student",
              instructor_detail=keep_instructor, **kw)
    with stg.stage("safe_layer", "checking"):
        view = student_view.build(raw)
    return {"view": view, "cost": raw["cost"], "tokens": raw["tokens"], "grade_meta": raw.get("grade_meta") or _grade_meta(None),
            "instructor": raw if keep_instructor else None}


def _log(log, user, question, res, lectures, kind="chat_answer", as_user=""):
    if not log:
        return
    answered = res["status"] == "answered" and res["basis"] in ("course_notes", "both")
    entry = {"mode": "qa", "kind": kind, "user": user, "question": question, "status": res["status"],
             "reason": res.get("reason", ""), "basis": res["basis"], "answered_from_notes": answered,
             "lectures": list(dict.fromkeys(lectures)), "cost": res["cost"], "tokens": res["tokens"],
             "answer_mode": res.get("mode", "normal"), "tier": res.get("tier", "none")}
    if res.get("web"):
        entry.update(web=True, web_urls=list(res.get("web_urls", [])))
    gm = res.get("grade_meta")
    if gm and res.get("grade") != "off":
        entry.update(grade=gm["grade"], grader_regens=gm["regens"], grader_ms=gm["latency_ms"], grader_cache_hit=gm["cache_hit"])
    if as_user:
        entry["as_user"] = as_user
    usage_log.log_event(entry)
