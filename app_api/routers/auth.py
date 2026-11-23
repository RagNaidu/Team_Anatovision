"""Sign in / out, who am I, and what may this student use."""
import time

from fastapi import APIRouter, Depends, Request, Response

from app_api import catalog, clientip, config, deps
from app_api.deps import Ctx, public_user
from app_api.errors import ApiError
from app_api.schemas import ChangePasswordIn, LoginIn, MeOut, Ok, ScopeOut, UserOut
from src import auth

router = APIRouter()
_fails = auth._FailsView("ip:")      # client address -> recent failed logins: rows in app_state.db (shared by every worker, kept over a restart)
WINDOW = 300


def _client(request):
    return clientip.client_ip(request)      # the proxy's X-Forwarded-For / X-Real-IP, believed only from a trusted proxy (TRUSTED_PROXY_CIDRS)


def _ip_blocked(ip, now):
    return auth.fail_count("ip:" + ip, now, WINDOW) >= config.login_ip_limit()


@router.post("/auth/login", response_model=UserOut, tags=["auth"])
def login(body: LoginIn, request: Request, response: Response, store=Depends(deps.sessions)):
    """Wrong login -> 401. Throttled: 5 failures for one username, or LOGIN_IP_MAX (20) failures from one address, in 5 minutes -> 429."""
    now, ip, username = time.time(), _client(request), body.username.strip()
    if _ip_blocked(ip, now) or auth.locked(username, now):
        raise ApiError(429, "Too many sign-in attempts. Wait a few minutes and try again.")
    user = auth.backend.authenticate(username, body.password, now)
    if user is None:
        auth.record_fail("ip:" + ip, now)
        raise ApiError(401, "Wrong username or password.")
    token = store.create(user["username"], now)
    response.set_cookie(config.COOKIE_NAME, token, max_age=config.SESSION_HOURS * 3600, httponly=True, samesite="lax",
                        secure=config.cookie_secure(), path="/")
    return {"user": public_user(user)}


@router.post("/auth/logout", response_model=Ok, tags=["auth"])
def logout(request: Request, response: Response, store=Depends(deps.sessions)):
    store.delete(request.cookies.get(config.COOKIE_NAME, ""))
    response.delete_cookie(config.COOKIE_NAME, path="/")
    return {"ok": True}


@router.post("/auth/change-password", response_model=Ok, tags=["auth"])
def change_password(body: ChangePasswordIn, request: Request, response: Response, ctx: Ctx = Depends(deps.current)):
    """The signed-in user chooses a new password (at least 10 characters).
    - Voluntary change: needs the current password; a wrong one counts as a failed sign-in (the same lockout). Clears must_change_password and ends this user's OTHER sessions
      (this one stays). 422 with the reason otherwise.
    - Forced first-login change: when THIS session's account has must_change_password (a temporary password from a roster, a reset or a bootstrap) the current password may be
      left out. Any other account that leaves it out gets 422 "Enter your current password." On success the flag is cleared and the session is ROTATED: every session of the
      account is ended and a new cookie is set on this response. The per-account lockout and the password rules apply to both."""
    username = ctx.real["username"]
    if not body.current_password:
        if not ctx.real.get("must_change_password"):
            raise ApiError(422, "Enter your current password.")
        try:
            auth.backend.set_password_forced(username, body.new_password)
        except auth.ForcedChangeNotAllowed as exc:
            raise ApiError(422, str(exc))
        except ValueError as exc:
            raise ApiError(429 if "Too many" in str(exc) else 422, str(exc))
        ctx.sessions.delete_user_sessions(username)                                   # rotate: the old token (and any other) is dead ...
        token = ctx.sessions.create(username, time.time())                            # ... and this response carries the new one
        response.set_cookie(config.COOKIE_NAME, token, max_age=config.SESSION_HOURS * 3600, httponly=True, samesite="lax",
                            secure=config.cookie_secure(), path="/")
        return {"ok": True}
    try:
        auth.backend.change_password(username, body.current_password, body.new_password)
    except ValueError as exc:
        raise ApiError(429 if "Too many" in str(exc) else 422, str(exc))
    ctx.sessions.delete_user_sessions(username, keep_token=ctx.token)
    return {"ok": True}


@router.get("/auth/me", response_model=MeOut, tags=["auth"])
def me(ctx: Ctx = Depends(deps.current)):
    preview = {"profile": "full" if ctx.student["username"] == "preview" else ctx.student["username"], "name": ctx.preview_name} if ctx.preview else None
    return {"user": public_user(ctx.real), "preview": preview}


@router.get("/scope", response_model=ScopeOut, tags=["scope"])
def scope(ctx: Ctx = Depends(deps.current)):
    """What this student may use. An instructor sees everything granted (or, while previewing, the previewed student's grants)."""
    allowed = ctx.allowed
    titles = set(allowed) if allowed is not None else None
    open_files = catalog.open_guides(allowed)
    return {"lectures": [{"id": l["id"], "title": l["title"], "granted": titles is None or l["title"] in titles} for l in catalog.lectures()],
            "guides": [{"id": g["id"], "class_number": g["class_number"], "title": g["title"], "lecture_ids": g["lecture_ids"],
                        "granted": g["file"] in open_files} for g in catalog.guides()]}
