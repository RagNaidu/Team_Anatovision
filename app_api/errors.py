"""Every non-2xx response is {"error": "<a message fit to show the user>"}: no stack traces, no framework detail."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("anatovision.api")


class ApiError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def respond(status, message, request=None):
    """{"error": message}; with the request, also {"request_id"} and an X-Request-ID header (so a student can quote it to support)."""
    rid = (request.scope.get("state") or {}).get("request_id", "") if request is not None else ""
    if rid:
        return JSONResponse({"error": message, "request_id": rid}, status_code=status, headers={"X-Request-ID": rid})
    return JSONResponse({"error": message}, status_code=status)


GENERIC = {400: "That request could not be understood.", 401: "Please sign in.", 403: "You do not have access to that.",
           404: "That was not found.", 405: "That method is not allowed here.", 409: "That cannot be done right now.",
           422: "Something in the request is not valid.", 429: "Too many attempts. Try again in a few minutes."}


def validation_message(exc):
    """The first problem, in plain words (field names only, never the submitted value)."""
    errors = exc.errors()
    if not errors:
        return GENERIC[422]
    e = errors[0]
    field = ".".join(str(x) for x in e.get("loc", ()) if x not in ("body", "query", "path"))
    kind = e.get("type", "")
    if kind == "missing":
        return f"“{field}” is required."
    if kind.startswith("string_too_long") or kind.startswith("too_long"):
        return f"“{field}” is too long."
    if kind.startswith("literal_error") or kind.startswith("enum"):
        return f"“{field}” has a value that is not allowed."
    return f"“{field}” is not valid." if field else GENERIC[422]


def install(app: FastAPI):
    @app.exception_handler(ApiError)
    async def _api(request: Request, exc: ApiError):
        return respond(exc.status, exc.message, request)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        return respond(exc.status_code, exc.detail if isinstance(exc.detail, str) and exc.status_code not in (404, 405) else
                       GENERIC.get(exc.status_code, "Something went wrong."), request)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return respond(422, validation_message(exc), request)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        log.exception("unhandled error")
        return respond(500, "Something went wrong on our side. Please try again.", request)
