"""The publish maintenance window: when the instructor may publish notes (publishing rebuilds and swaps the search index).

PUBLISH_WINDOW  "18:00-07:00" (24-hour clock, may cross midnight; several windows separated by commas). Empty (default) = always allowed.
PUBLISH_TZ      the time zone the window is read in (default America/New_York).
Outside the window the Publish endpoint answers 409 {"error": "publish_window"} unless the request carries override=true.
"""
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

DEFAULT_TZ = "America/New_York"
_RANGE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$")


class WindowError(ValueError):
    pass


def _env(name, default=""):
    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    return (os.environ.get(name) or default).strip()


def tz_name():
    return _env("PUBLISH_TZ", DEFAULT_TZ)


def zone():
    try:
        return ZoneInfo(tz_name())
    except (ZoneInfoNotFoundError, ValueError):
        raise WindowError(f"PUBLISH_TZ is not a known time zone: {tz_name()}") from None


def parse(text):
    """'18:00-07:00,12:00-13:00' -> [(start_minute, end_minute)]. Raises WindowError on anything else."""
    out = []
    for part in [p for p in (text or "").split(",") if p.strip()]:
        m = _RANGE.match(part)
        if not m:
            raise WindowError(f'PUBLISH_WINDOW must look like "18:00-07:00" (got "{part.strip()}")')
        h1, m1, h2, m2 = (int(x) for x in m.groups())
        if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59:
            raise WindowError(f'PUBLISH_WINDOW has a time that does not exist: "{part.strip()}"')
        a, b = h1 * 60 + m1, h2 * 60 + m2
        if a == b:
            raise WindowError(f'PUBLISH_WINDOW "{part.strip()}" starts and ends at the same time')
        out.append((a, b))
    return out


def configured():
    return _env("PUBLISH_WINDOW")


def _now():
    return datetime.now(zone())


def is_open(now=None, text=None):
    """True when publishing is allowed now (always, if no window is set)."""
    ranges = parse(configured() if text is None else text)
    if not ranges:
        return True
    zone_ = zone()
    now = _now() if now is None else (now.astimezone(zone_) if now.tzinfo else now.replace(tzinfo=zone_))
    minute = now.hour * 60 + now.minute
    return any((a <= minute < b) if a < b else (minute >= a or minute < b) for a, b in ranges)


def status(now=None):
    """{"window": "18:00-07:00" | "", "tz": "...", "open": bool} for GET /api/meta and the 409 message. A broken setting reads as always open (production refuses to start with one)."""
    try:
        return {"window": configured(), "tz": tz_name(), "open": is_open(now)}
    except WindowError:
        return {"window": "", "tz": tz_name(), "open": True}


def refusal(now=None):
    s = status(now)
    return (f"Publishing is only allowed between {s['window'].replace(',', ', ').replace('-', ' and ')} ({s['tz']}), so students are not asking while the search index is rebuilt. "
            "If this cannot wait, publish with the override option.")


def problems():
    """Sentences for startup.problems(): PUBLISH_WINDOW / PUBLISH_TZ that cannot be read."""
    out = []
    try:
        parse(configured())
    except WindowError as exc:
        out.append(str(exc) + ".")
    try:
        zone()
    except WindowError as exc:
        out.append(str(exc) + ".")
    return out
