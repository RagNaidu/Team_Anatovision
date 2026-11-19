"""POST /api/ask and the "report an error" flag. Both wrap existing code: service.ask_for_student and student_report.report_error."""
import asyncio
import json
import os
import re
import threading
import time
import uuid

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from app_api import admission, catalog, config, convert, deps
from app_api.deps import Ctx
from app_api.errors import ApiError
from app_api.routers import chats
from app_api.schemas import AskIn, AskStatus, FeedbackIn, FlagIn, Message, Ok
from src import appstate, chat_store, feedback, gateway, ratelimit, service, student_report, usage
from src import stagetime
from src import query as qry

router = APIRouter(tags=["ask"])
BODY_TYPE = re.compile(r"^(more|average|less) fat, (more|average|less) muscle, (large|average|small) build$")


def scope_titles(ctx, lecture_ids):
    """The lectures the search may use: the grants, narrowed to the lectures the student picked (as the Streamlit sidebar does)."""
    allowed = ctx.allowed
    if not lecture_ids:
        return allowed
    chosen = []
    for lid in lecture_ids:
        title = catalog.lecture_title(lid)
        if title is None:
            raise ApiError(422, "One of the lectures you picked does not exist.")
        if title in allowed:
            chosen.append(title)
    return chosen or allowed


class Progress:
    """Which of five stage words each running question has reached: searching -> reading -> writing -> checking -> verifying -> done. Nothing else is kept,
    so nothing of an answer (and nothing the safe layer has not seen) can leave through it. A word never goes backwards; an entry is dropped 2 minutes after
    its last change, and belongs to the user who asked. The rows are in app_state.db (table ask_progress), so a poll can be answered by any worker and a
    restart does not lose a running question's stage."""
    ORDER = stagetime.PHASES + ("done",)
    KEEP = 120

    def start(self, rid, owner):
        now = time.time()
        with appstate.txn() as con:
            con.execute("DELETE FROM ask_progress WHERE updated < ?", (now - self.KEEP,))
            row = con.execute("SELECT owner FROM ask_progress WHERE request_id = ?", (rid,)).fetchone()
            if row is not None and row["owner"] != owner:
                raise ApiError(409, "That request id is already in use.")
            con.execute("INSERT INTO ask_progress (request_id, owner, stage, rank, updated) VALUES (?,?,?,0,?) "
                        "ON CONFLICT(request_id) DO UPDATE SET stage = excluded.stage, rank = 0, updated = excluded.updated", (rid, owner, self.ORDER[0], now))

    def move(self, rid, stage, owner=None):
        """Advance to `stage` (never backwards). With `owner`, only that user's own entry moves (a refused start must not touch another user's request)."""
        rank = self.ORDER.index(stage)
        with appstate.txn() as con:
            con.execute("UPDATE ask_progress SET stage = ?, rank = ?, updated = ? WHERE request_id = ? AND rank < ? AND (? IS NULL OR owner = ?)",
                        (stage, rank, time.time(), rid, rank, owner, owner))

    def get(self, rid, owner):
        with appstate.read() as con:
            row = con.execute("SELECT owner, stage, updated FROM ask_progress WHERE request_id = ?", (rid,)).fetchone()
        if row is None or row["owner"] != owner or time.time() - row["updated"] > self.KEEP:
            raise ApiError(404, "No question with that id is being answered.")
        return row["stage"]


_PROGRESS = Progress()


def progress_of(request: Request) -> Progress:
    return _PROGRESS                                       # stateless: the state is in the database


def log_timing(question, brief, rec, total, tokens=None):
    """Server-side only, and only when API_TIMING_LOG names a file (the sandbox sets it): one JSON line per question with the time of each stage.
    Never sent to a client and never written otherwise."""
    path = os.environ.get("API_TIMING_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), "question": question, "brief": brief, "total": round(total, 3), "tokens": tokens, "stages": rec.rows}) + "\n")


def history_of(chat):
    """Earlier turns in the shape src/query.py expects: [{"role": "user", "text"}, {"role": "assistant", "result"}]."""
    msgs = [{"role": "user", "text": m["text"]} if m["role"] == "user" else {"role": "assistant", "result": m["result"]}
            for m in chat["messages"]]
    return qry.recent_turns(msgs)


def rate_check(ctx, key):
    """429 with Retry-After when this STUDENT is over a per-user limit (src/ratelimit.py). Professors, and a professor's preview, are exempt."""
    if ctx.is_instructor:
        return
    try:
        ratelimit.check(ctx.real["username"], key)
    except ratelimit.RateLimited as exc:
        raise ApiError(429, exc.message, retry_after=exc.retry_after)


def prepare(body, request, ctx):
    """Everything that can be refused cheaply, before the request waits for a place: the question, the body type, the chat, the per-user limit."""
    question = body.question.strip()
    if not question:
        raise ApiError(422, "Type a question first.")
    if len(question) > config.MAX_QUESTION:
        raise ApiError(422, service.too_long_message(len(question)))
    body_type = (body.body_type or "").strip()
    if body_type and not BODY_TYPE.match(body_type):
        raise ApiError(422, "The body type is not one of the choices.")
    chat = chats.need_chat(request, ctx, body.chat_id)
    if not ctx.preview and not chats.store().can_add_turn(ctx.real["username"], body.chat_id):
        raise ApiError(409, chat_store.CHAT_FULL)
    rate_check(ctx, "ask")
    return question, body_type, chat


@router.post("/ask", response_model=Message)
async def ask(body: AskIn, request: Request, ctx: Ctx = Depends(deps.student_ctx), rt=Depends(deps.runtime), progress: Progress = Depends(progress_of)):
    """async on purpose: waiting for a place costs no worker thread (see app_api/admission.py). Order: refuse cheaply (a short thread hop), wait on the event
    loop for one of ASK_MAX_CONCURRENT places (503 busy after GATEWAY_QUEUE_TIMEOUT_S), then run the synchronous pipeline in a worker thread.
    The WHOLE request is capped by ASK_HARD_DEADLINE_S (503 busy, "taking longer than usual"). A thread cannot be killed, so after that cap its work is
    marked abandoned (it saves nothing) and its place in the gate is given back only when it has really finished."""
    loop = asyncio.get_running_loop()
    end = loop.time() + gateway.ask_hard_deadline()

    def left():
        r = end - loop.time()
        if r <= 0:
            raise gateway.HardDeadline()
        return r
    rid = body.request_id
    abandoned = threading.Event()
    try:
        try:
            question, body_type, chat = await asyncio.wait_for(run_in_threadpool(prepare, body, request, ctx), left())
        except asyncio.TimeoutError:
            raise gateway.HardDeadline() from None
        if rid:
            await run_in_threadpool(progress.start, rid, ctx.owner)          # a database write: never on the event loop
        gate = admission.gate(request.app)
        sem = await gate.acquire(min(gateway.queue_timeout(), left()))
        fut = asyncio.ensure_future(run_in_threadpool(answer, body, request, ctx, rt, progress, question, body_type, chat, abandoned))
        fut.add_done_callback(lambda _f: admission.release(sem))       # the place is free when the work has ended, not when the client stopped waiting
        try:
            return await asyncio.wait_for(asyncio.shield(fut), left())
        except asyncio.TimeoutError:
            abandoned.set()
            fut.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)   # nobody awaits it any more: do not log "never retrieved"
            raise gateway.HardDeadline() from None
    finally:
        if rid:
            await asyncio.shield(run_in_threadpool(progress.move, rid, "done", ctx.owner))


def answer(body, request, ctx, rt, progress, question, body_type, chat, abandoned=None):
    """The synchronous pipeline (retrieval, the model calls, the grader, saving the turn). Runs in a worker thread, after admission."""
    user = ctx.real["username"]
    if not ctx.is_instructor:
        ratelimit.record(user, "ask")
    allowed = scope_titles(ctx, body.lecture_ids)
    brief = body.length != "detailed"
    t0 = time.perf_counter()
    rid = body.request_id
    rec = stagetime.Recorder(on_phase=(lambda phase: progress.move(rid, phase, ctx.owner)) if rid else None)
    with stagetime.use(rec):
        reply = service.ask_for_student(
            question, body_type, brief, allowed, runtime=rt, session_cost=ctx.cost, cap=usage.load_settings()["spending_cap_usd"],
            history=history_of(chat), user=user, as_user=ctx.student["username"] if ctx.preview else "",
            kind="professor_preview" if ctx.preview else "chat_answer",
            request_id=rid or getattr(request.state, "request_id", ""))
    request.state.grade_meta = reply.get("grade_meta")           # numbers only: the request log adds grade, regens, grader ms, cache hit (never text)
    log_timing(question, brief, rec, time.perf_counter() - t0, reply["tokens"])
    ctx.sessions.add_cost(ctx.token, reply["cost"])
    timing = int((time.perf_counter() - t0) * 1000)
    if abandoned is not None and abandoned.is_set():             # the client was already told "taking longer than usual": save nothing under their name
        raise ApiError(503, "abandoned")
    view, now, n = reply["view"], time.time(), len(chat["messages"])
    if ctx.preview:
        mid = f"{body.chat_id}:{n + 1}"
        chat["messages"] += [{"seq": n, "created": now, "role": "user", "text": question},
                             {"seq": n + 1, "created": now, "role": "assistant", "result": view, "brief": brief, "timing_ms": timing}]
        chat["updated"] = now
        if not n:
            chat["title"] = chat_store.make_title(question)
    else:
        s = chats.store()
        try:
            s.add_turn(user, body.chat_id, question, view, brief, now, timing)
            if n == 0 and chat["title"] == chats.NEW:
                s.rename_chat(user, body.chat_id, chat_store.make_title(question))
        except chat_store.ChatLimit as exc:
            raise ApiError(409, str(exc))
    return convert.assistant_message(view, id=convert.message_id(body.chat_id, n + 1), created=now, timing_ms=timing, allowed=ctx.allowed)


@router.get("/ask/status/{request_id}", response_model=AskStatus)
def ask_status(request_id: str, ctx: Ctx = Depends(deps.student_ctx), progress: Progress = Depends(progress_of)):
    """Where a question is: searching | reading | writing | checking | done. Send POST /api/ask with a `request_id`, then poll this once a second.
    Only the stage word is returned. The answer itself arrives whole in the POST response, after the student-safe layer has run. 404 until the
    POST has registered the id (treat it as "searching"), and for another user's id."""
    return {"stage": progress.get(request_id, ctx.owner)}


@router.post("/messages/{message_id}/feedback", response_model=Ok)
def feedback_message(message_id: str, body: FeedbackIn, request: Request, ctx: Ctx = Depends(deps.student_ctx)):
    """A student's thumb on one of their OWN answers: value up | down (replaces an earlier one) or none (removes it). A preview saves nothing.
    404 for a message that is not theirs or not an answer."""
    chat_id, seq = convert.parse_message_id(message_id)
    if chat_id is None:
        raise ApiError(404, "That message was not found.")
    chat = chats.need_chat(request, ctx, chat_id)
    if not any(m["seq"] == seq and m["role"] == "assistant" for m in chat["messages"]):
        raise ApiError(404, "That message was not found.")
    if not ctx.preview:
        feedback.set_value(ctx.real["username"], message_id, body.value)
    return {"ok": True}


@router.post("/messages/{message_id}/flag", response_model=Ok)
def flag_message(message_id: str, body: FlagIn, request: Request, ctx: Ctx = Depends(deps.student_ctx)):
    """A student's "Report an error": goes to the instructor's queue (data/flags.jsonl, type student_report). A preview saves nothing."""
    chat_id, seq = convert.parse_message_id(message_id)
    if chat_id is None:
        raise ApiError(404, "That message was not found.")
    chat = chats.need_chat(request, ctx, chat_id)
    msg = next((m for m in chat["messages"] if m["seq"] == seq and m["role"] == "assistant"), None)
    if msg is None:
        raise ApiError(404, "That message was not found.")
    if ctx.preview:
        return {"ok": True}
    prev = next((m for m in chat["messages"] if m["seq"] == seq - 1 and m["role"] == "user"), None)
    reason = body.reason.strip()
    comment = (body.comment or "").strip()
    if reason not in student_report.REASONS:
        comment, reason = (f"{reason} {comment}").strip(), "Something else"
    result = msg["result"]
    cites = [c["cite"] for c in result.get("citations", [])]
    student_report.report_error(ctx.real["username"], prev["text"] if prev else "", result.get("answer_text", ""), cites, reason, comment,
                                convert.web_urls(result), grade=result.get("grade", ""))
    return {"ok": True}
