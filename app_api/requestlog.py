"""One JSON line per request, and an X-Request-ID on every response.

Logged: request_id, method, path TEMPLATE (the route pattern such as /api/chats/{chat_id}, never the raw URL), status, duration_ms, role
("anonymous" | "student" | "instructor"). NEVER logged: question text, usernames, cookies, headers, query strings, bodies.
REQUEST_LOG=off turns the lines off (the header stays). A client-sent X-Request-ID is kept only if it is 8-64 characters of [A-Za-z0-9_-]
(so a proxy's id is reused, and nothing can inject a log line); otherwise a new one is made.
"""
import json
import logging
import os
import re
import time
import uuid

log = logging.getLogger("anatovision.request")
VALID_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def enabled():
    return (os.environ.get("REQUEST_LOG") or "on").strip().lower() not in ("off", "0", "false", "no")


def request_id_of(scope):
    return (scope.get("state") or {}).get("request_id", "")


def new_request_id(headers):
    sent = ""
    for k, v in headers:
        if k == b"x-request-id":
            sent = v.decode("latin-1")
            break
    return sent if VALID_ID.match(sent) else uuid.uuid4().hex[:16]


def template_of(scope):
    """The route pattern with its prefix: "/api/chats/{chat_id}". The router keeps routes without the include prefix ("/chats/{chat_id}"),
    so the prefix is taken from the front of the real path (static segments only, e.g. "/api"); the parameter values are never used."""
    pattern = getattr(scope.get("route"), "path", None)
    if not pattern:
        return "(unmatched)"
    raw, tail = [x for x in scope.get("path", "").split("/") if x], [x for x in pattern.split("/") if x]
    if not tail or tail[0].startswith("{") or tail[0] not in raw:
        return pattern
    return "/" + "/".join(raw[:raw.index(tail[0])] + tail)


class RequestLogMiddleware:
    """Pure ASGI (no BaseHTTPMiddleware): it adds no thread hop and sees the route the router chose."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid = new_request_id(scope.get("headers", []))
        scope.setdefault("state", {})["request_id"] = rid
        t0, seen = time.perf_counter(), {"status": 500}

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                seen["status"] = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                headers.append((b"x-request-id", rid.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            if enabled():
                log.info(json.dumps({"event": "request", "request_id": rid, "method": scope.get("method", ""), "path": template_of(scope),
                                     "status": seen["status"], "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                                     "role": (scope.get("state") or {}).get("role", "anonymous")}))
