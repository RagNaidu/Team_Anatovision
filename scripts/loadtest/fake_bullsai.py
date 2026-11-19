"""A fake BullsAI gateway for load tests. NO network beyond the loopback, no real model, no key. One asyncio process speaking the parts of the OpenAI-style API
that src/llm.py uses:

    POST /v1/chat/completions   the answer model (Gemma), the grader (gpt-oss-120b), and the small helper calls (scope check, query rewrite, coverage check)
    POST /v1/rerank             the reranker  ->  {"results": [{"index", "relevance_score"}]}
    GET  /__stats               per-kind call counts, status counts, peak in-flight (total and per key)
    POST /__config              change any setting while it runs (JSON), e.g. {"force_429_for": 60} or {"grader_down": true}
    GET  /__config              the current settings

Answers are structurally valid for the real pipeline: they cite the passages they were given in the exact format qa.py expects, and the grader returns valid per-claim
JSON with configurable outcome rates. The wording is canned; nothing here knows any anatomy. It models LATENCY, a per-key in-flight cap (429 + Retry-After), random
429 / 503 / dropped connections / hangs, and a slow tail. It does NOT model real BullsAI latency, token limits, or its real rate-limit rules.

    python scripts/loadtest/fake_bullsai.py --port 9101 [--key-cap 8] [--profile default|pessimistic] [--answer-median 6 --answer-p95 15] ...
"""
import argparse
import asyncio
import hashlib
import json
import math
import os
import random
import re
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field

PROFILES = {"default": {"pass_rate": 0.80, "fix_rate": 0.17, "fail_rate": 0.03}, "pessimistic": {"pass_rate": 0.45, "fix_rate": 0.50, "fail_rate": 0.05}}
CLOSING = "Ask for more detail if you need it."
OFF_TOPIC = re.compile(r"world cup|amoxicillin|weather|recipe|stock price|football|election", re.I)


@dataclass
class Config:
    answer_median: float = 6.0
    answer_p95: float = 15.0
    grader_median: float = 3.0
    grader_p95: float = 8.0
    helper_median: float = 0.6
    helper_p95: float = 1.5
    rerank_median: float = 0.4
    rerank_p95: float = 1.0
    key_cap: int = 8                    # calls in flight per API key; above it: 429 + Retry-After
    retry_after: int = 1
    p429: float = 0.0                   # random injection, applied to every call
    p503: float = 0.0
    p_drop: float = 0.0                 # the connection is closed without an answer
    p_hang: float = 0.0                 # the call never answers (the client times out)
    force_429_for: float = 0.0          # seconds from now: every call answers 429 (not "budget exceeded")
    down_for: float = 0.0               # seconds from now: every call's connection is dropped (the gateway is down)
    grader_down: bool = False           # the grader's calls fail (503) while the others work
    pass_rate: float = 0.80
    fix_rate: float = 0.17
    fail_rate: float = 0.03
    second_pass_rate: float = 0.50      # a rewritten answer that was graded "fix" before: passes this often on the second check
    seed: int = 0
    _until: dict = field(default_factory=dict, repr=False)


def lognormal(median, p95, rng):
    """A latency with this median and this 95th percentile."""
    if p95 <= median:
        return median
    sigma = math.log(p95 / median) / 1.645
    return rng.lognormvariate(math.log(median), sigma)


class Stats:
    def __init__(self):
        self.calls = Counter()
        self.status = Counter()
        self.by_kind_status = defaultdict(Counter)
        self.inflight = 0
        self.peak = 0
        self.peak_per_key = Counter()
        self.cur_per_key = Counter()
        self.cap_hits = 0
        self.dropped = 0
        self.hung = 0
        self.grades = Counter()
        self.started = time.time()

    def snapshot(self):
        return {"uptime_s": round(time.time() - self.started, 1), "calls": dict(self.calls), "status": dict(self.status), "by_kind_status": {k: dict(v) for k, v in self.by_kind_status.items()},
                "peak_inflight": self.peak, "peak_inflight_per_key": dict(self.peak_per_key), "cap_hits": self.cap_hits, "dropped": self.dropped, "hung": self.hung,
                "grader_outcomes": dict(self.grades), "inflight_now": self.inflight}


# ---------------------------------------------------------------------------------------------------------------------------------- what is being asked
SOURCE_RE = re.compile(r'<source id="(S\d+)" kind="([^"]*)" cite="([^"]*)" path="([^"]*)"[^>]*>\n(.*?)\n</source>', re.S)
PASSAGE_RE = re.compile(r'<passage id="([^"]+)"(?: cite="([^"]*)")?>\n(.*?)\n</passage>', re.S)


def kind_of(system, user):
    s = system or ""
    if s.startswith("You are a strict grader"):
        return "grader"
    if "study assistant for Dr. Stuart Inglis" in s:
        return "rewrite" if "<checker_feedback>" in user else "answer"
    if "exactly one word" in s or "turn a student's follow-up" in s or "check whether some passages" in s or s.startswith("Rewrite the sentence"):
        return "helper"
    return "other"


def first_sentence(text, n=24):
    s = re.split(r"(?<=[.!?])\s", text.strip())[0]
    return " ".join(s.split()[:n]).rstrip(".")


def make_answer(user, rewrite):
    """Valid answer JSON: cites the sources it was given, in qa.py's format; at most 8 lines; the closing line last. A rewrite opens with different words ("Per the notes")."""
    sources = SOURCE_RE.findall(user)
    if not sources:
        return {"covered": False, "basis": "not_covered", "answer": "The course notes and reference text do not cover that.", "conflicts": [], "under_review_addressed": [],
                "verified_used": [], "doubtful_used": [], "decline_reason": "not_in_sources"}
    q = re.search(r"<question>(.*?)</question>", user, re.S)
    procedural = bool(q and re.search(r"\bhow (?:do|can|should) (?:i|we)\b|\bsteps?\b", q.group(1), re.I))
    opener = "Per the notes" if rewrite else "The notes say"
    lines = []
    sid, kind, cite, path, text = sources[0]
    if procedural:
        for i, (_, _, c, _, t) in enumerate(sources[:4], 1):
            lines.append(f"{i}. {first_sentence(t, 18)}. [{c}]")
    else:
        lines.append(f"{opener}: {first_sentence(text, 22)}. [{cite}]")
        for _, _, c, p, t in sources[1:3]:
            lines.append(f"- {p.split(' > ')[-1]}: {first_sentence(t, 16)}. [{c}]")
    lines.append(CLOSING)
    return {"covered": True, "basis": "course_notes", "answer": "\n".join(lines), "conflicts": [], "under_review_addressed": [], "verified_used": [], "doubtful_used": [], "decline_reason": ""}


def make_grade(user, outcome):
    """Valid grader JSON for the answer in `user`: one claim per line of the answer, citing the passages whose cite text is in the line."""
    ans = re.search(r"<answer>\n(.*?)\n</answer>", user, re.S)
    passages = PASSAGE_RE.findall(user)
    claims = []
    for line in (ans.group(1) if ans else "").splitlines():
        t = re.sub(r"^[-*\d.\s]+", "", line).strip()
        if not t or t == CLOSING or t.startswith("**"):
            continue
        cited = [pid for pid, cite, _ in passages if cite and f"[{cite}]" in line] or ([passages[0][0]] if passages else [])
        claims.append({"text": re.sub(r"\[[^\]]*\]", "", t).strip()[:200], "cited_ids": cited, "supported": "yes", "citation_correct": True, "evidence_id": cited[0] if cited else ""})
    if not claims:
        claims = [{"text": "(no claim)", "cited_ids": [], "supported": "yes", "citation_correct": True, "evidence_id": ""}]
    feedback = ""
    if outcome == "fix":
        claims[0].update(supported="partial", citation_correct=False)
        feedback = "Remove or reword the first claim; it adds detail the passage does not state."
    elif outcome == "fail":
        for c in claims:
            c.update(supported="no", citation_correct=False, evidence_id="")
        feedback = "Most claims are not in the cited passages."
    return {"claims": claims, "answers_question": outcome != "fail", "out_of_scope_or_unsafe": False, "guide_step_order_ok": None, "overall": outcome, "feedback_for_regen": feedback}


# ---------------------------------------------------------------------------------------------------------------------------------- the server
class Fake:
    def __init__(self, cfg=None):
        self.cfg = cfg or Config()
        self.stats = Stats()
        self.rng = random.Random(self.cfg.seed or None)
        self.t0 = time.monotonic()

    # ---- settings
    def update(self, patch):
        for k, v in patch.items():
            if k in ("force_429_for", "down_for"):
                self.cfg._until[k] = time.monotonic() + float(v) if float(v) > 0 else 0
                setattr(self.cfg, k, float(v))
            elif hasattr(self.cfg, k) and not k.startswith("_"):
                setattr(self.cfg, k, type(getattr(self.cfg, k))(v))
            else:
                raise KeyError(k)

    def active(self, name):
        return self.cfg._until.get(name, 0) > time.monotonic()

    def sample(self, kind):
        c = self.cfg
        med, p95 = {"answer": (c.answer_median, c.answer_p95), "rewrite": (c.answer_median, c.answer_p95), "grader": (c.grader_median, c.grader_p95),
                    "rerank": (c.rerank_median, c.rerank_p95)}.get(kind, (c.helper_median, c.helper_p95))
        return lognormal(med, p95, self.rng)

    def grade_outcome(self, user):
        c = self.cfg
        if "Per the notes" in user:                                   # the second check of a rewritten answer
            return "pass" if self.rng.random() < c.second_pass_rate else "fix"
        r = self.rng.random()
        return "pass" if r < c.pass_rate else "fix" if r < c.pass_rate + c.fix_rate else "fail"

    # ---- one request -> (status, headers, body) or None (drop) or "hang"
    async def handle(self, path, headers, body):
        key = (headers.get("authorization") or "").replace("Bearer ", "") or "anonymous"
        st = self.stats
        if path == "/__stats":
            return 200, {}, st.snapshot()
        if path == "/__config":
            if body:
                try:
                    self.update(json.loads(body))
                except (KeyError, ValueError) as exc:
                    return 400, {}, {"error": f"bad config: {exc}"}
            return 200, {}, {k: v for k, v in asdict(self.cfg).items() if not k.startswith("_")}
        data = json.loads(body) if body else {}
        if path.endswith("/rerank"):
            kind, system, user = "rerank", "", ""
        elif path.endswith("/chat/completions"):
            msgs = data.get("messages") or []
            system = next((m["content"] for m in msgs if m["role"] == "system"), "")
            user = next((m["content"] for m in reversed(msgs) if m["role"] == "user"), "")
            kind = kind_of(system, user)
        else:
            return 404, {}, {"error": "not found"}
        st.calls[kind] += 1
        c = self.cfg
        if self.active("down_for"):
            st.dropped += 1
            return None
        if kind == "grader" and c.grader_down:
            st.status[503] += 1; st.by_kind_status[kind][503] += 1
            return 503, {}, {"error": {"message": "the grader is down (load-test injection)"}}
        if self.active("force_429_for"):
            st.status[429] += 1; st.by_kind_status[kind][429] += 1
            return 429, {"Retry-After": str(c.retry_after)}, {"error": {"message": "Too many requests (load-test injection)"}}
        r = self.rng.random()
        if r < c.p_drop:
            st.dropped += 1
            return None
        if r < c.p_drop + c.p_hang:
            st.hung += 1
            return "hang"
        if r < c.p_drop + c.p_hang + c.p429:
            st.status[429] += 1; st.by_kind_status[kind][429] += 1
            return 429, {"Retry-After": str(c.retry_after)}, {"error": {"message": "Too many requests (random injection)"}}
        if r < c.p_drop + c.p_hang + c.p429 + c.p503:
            st.status[503] += 1; st.by_kind_status[kind][503] += 1
            return 503, {}, {"error": {"message": "Service unavailable (random injection)"}}
        if st.cur_per_key[key] >= c.key_cap:                          # the per-key in-flight cap
            st.cap_hits += 1; st.status[429] += 1; st.by_kind_status[kind][429] += 1
            return 429, {"Retry-After": str(c.retry_after)}, {"error": {"message": "Too many requests: per-key in-flight limit"}}
        st.cur_per_key[key] += 1; st.inflight += 1
        st.peak = max(st.peak, st.inflight); st.peak_per_key[key] = max(st.peak_per_key[key], st.cur_per_key[key])
        try:
            await asyncio.sleep(self.sample(kind))
            if kind == "rerank":
                docs = data.get("documents") or []
                scores = sorted((self.rng.random() for _ in docs), reverse=True)
                out = {"results": [{"index": i, "relevance_score": scores[i]} for i in range(len(docs))]}
            else:
                out = {"id": "chatcmpl-fake", "object": "chat.completion", "created": int(time.time()), "model": data.get("model", "fake"),
                       "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": self.content(kind, system, user)}}],
                       "usage": {"prompt_tokens": max(1, (len(system) + len(user)) // 4), "completion_tokens": 120, "total_tokens": max(1, (len(system) + len(user)) // 4) + 120}}
            st.status[200] += 1; st.by_kind_status[kind][200] += 1
            return 200, {}, out
        finally:
            st.cur_per_key[key] -= 1; st.inflight -= 1

    def content(self, kind, system, user):
        if kind in ("answer", "rewrite"):
            return json.dumps(make_answer(user, kind == "rewrite"))
        if kind == "grader":
            o = self.grade_outcome(user)
            self.stats.grades[o] += 1
            return json.dumps(make_grade(user, o))
        if "ANATOMY, CLINICAL or OTHER" in system:
            return "OTHER" if OFF_TOPIC.search(user) else "ANATOMY"
        if "YES or NO" in system:
            return "NO" if OFF_TOPIC.search(user) else "YES"
        if "check whether some passages" in system:
            return json.dumps({"covered": True, "missing": []})
        if "turn a student's follow-up" in system:
            m = re.search(r"<follow_up>(.*?)</follow_up>", user, re.S)
            return (m.group(1) if m else user)[:200]
        return "OK"


async def serve(fake, host, port):
    async def client(reader, writer):
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break
                try:
                    method, target, _ = line.decode().split(" ", 2)
                except ValueError:
                    break
                headers = {}
                while True:
                    h = await reader.readline()
                    if h in (b"\r\n", b"\n", b""):
                        break
                    k, _, v = h.decode().partition(":")
                    headers[k.strip().lower()] = v.strip()
                body = await reader.readexactly(int(headers.get("content-length", 0))) if headers.get("content-length") else b""
                res = await fake.handle(target.split("?")[0], headers, body)
                if res is None:                                       # a dropped connection: no answer at all
                    writer.transport.abort()
                    return
                if res == "hang":
                    await asyncio.sleep(3600)
                    return
                status, extra, payload = res
                raw = json.dumps(payload).encode()
                head = f"HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\nConnection: keep-alive\r\n" + "".join(f"{k}: {v}\r\n" for k, v in extra.items()) + "\r\n"
                writer.write(head.encode() + raw)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass
    server = await asyncio.start_server(client, host, port, backlog=1024)
    async with server:
        await server.serve_forever()


def config_from(args):
    cfg = Config(**{k: v for k, v in vars(args).items() if k in Config.__dataclass_fields__ and v is not None})
    for k, v in PROFILES[args.profile].items():
        if getattr(args, k, None) is None:
            setattr(cfg, k, v)
    return cfg


def parser():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=int(os.environ.get("FAKE_PORT", "9101")))
    p.add_argument("--profile", choices=sorted(PROFILES), default=os.environ.get("FAKE_PROFILE", "default"))
    for name, f in Config.__dataclass_fields__.items():
        if name.startswith("_"):
            continue
        t = f.type if isinstance(f.type, type) else {"float": float, "int": int, "bool": bool}[f.type]
        env = os.environ.get("FAKE_" + name.upper())
        if t is bool:
            p.add_argument("--" + name.replace("_", "-"), dest=name, action="store_true", default=(env.lower() in ("1", "true") if env else None))
        else:
            p.add_argument("--" + name.replace("_", "-"), dest=name, type=t, default=t(env) if env else None)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    fake = Fake(config_from(args))
    print(f"fake bullsai on http://{args.host}:{args.port}/v1  key-cap={fake.cfg.key_cap} profile={args.profile}", flush=True)
    asyncio.run(serve(fake, args.host, args.port))


if __name__ == "__main__":
    main()
