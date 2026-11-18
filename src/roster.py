"""Bulk student accounts from a CSV (the fallback until single sign-on): validate, preview, then create in one transaction.

CSV columns: username (required), name (optional), lectures (optional: lecture ids separated by ";", for example L09-the-hand;L10-...). UTF-8, with or without a
BOM, at most MAX_ROWS rows. preview() creates NOTHING; it stores the parsed rows under an import id (for the person who uploaded them) and returns what is wrong.
confirm() creates every account in one transaction with a one-time temporary password each (src/auth.create_students) and returns them as a CSV for ONE download:
the passwords are not stored anywhere (only their scrypt hashes), not logged, and not written to any audit log.
"""
import csv
import io
import json
import re
import time
import uuid

from src import appstate, auth

MAX_ROWS = 300
MAX_BYTES = 512 * 1024
KEEP_SECONDS = 3600
USERNAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$")


class RosterError(ValueError):
    """A problem with the whole file (not one row): str(exc) is fit to show."""


def parse(data):
    """bytes -> [{"row", "username", "name", "lecture_ids"}] (row = the line number in the file, the header being line 1)."""
    if len(data) > MAX_BYTES:
        raise RosterError("That file is too large for a class list.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise RosterError("The file is not UTF-8 text. Save it as CSV (UTF-8) and try again.") from None
    if not text.strip():
        raise RosterError("The file has no students in it.")
    reader = csv.DictReader(io.StringIO(text))
    names = [(h or "").strip().lower() for h in (reader.fieldnames or [])]
    if "username" not in names:
        raise RosterError("The first line must name the columns, and “username” is required (optional: name, lectures).")
    reader.fieldnames = names
    rows = []
    for n, rec in enumerate(reader, 2):
        if not any((v or "").strip() for v in rec.values() if isinstance(v, str)):
            continue                                          # an empty line
        rows.append({"row": n, "username": (rec.get("username") or "").strip(), "name": (rec.get("name") or "").strip(),
                     "lecture_ids": [x.strip() for x in (rec.get("lectures") or "").split(";") if x.strip()]})
        if len(rows) > MAX_ROWS:
            raise RosterError(f"At most {MAX_ROWS} students can be imported at once.")
    if not rows:
        raise RosterError("The file has no students in it.")
    return rows


def check(rows, lecture_title, existing):
    """Problems per row. lecture_title(id) -> title or None; existing = the usernames that already have an account. -> [{"row", "username", "name", "lectures", "problems": [...]}]"""
    seen, out = {}, []
    for r in rows:
        problems, titles = [], []
        u = r["username"]
        if not USERNAME.match(u):
            problems.append("The username must be 3 to 40 letters, digits, dots, dashes or underscores.")
        elif u in auth.DEMO_USERNAMES:
            problems.append("That username is reserved.")
        if u in existing:
            problems.append("An account with this username already exists.")
        if u and u in seen:
            problems.append(f"The username is repeated (also on line {seen[u]}).")
        seen.setdefault(u, r["row"])
        for lid in r["lecture_ids"]:
            t = lecture_title(lid)
            if t is None:
                problems.append(f"Unknown lecture id: {lid}")
            else:
                titles.append(t)
        out.append({"row": r["row"], "username": u, "name": r["name"] or u, "lectures": titles, "problems": problems})
    return out


def preview(owner, data, lecture_title):
    """Validate and remember the rows. Creates no account. -> {"import_id", "total", "valid", "invalid", "rows"}"""
    rows = check(parse(data), lecture_title, set(auth.load_users()))
    iid, now = uuid.uuid4().hex[:16], time.time()
    with appstate.txn() as con:
        con.execute("DELETE FROM roster_imports WHERE created < ?", (now - KEEP_SECONDS,))
        con.execute("INSERT INTO roster_imports (import_id, owner, created, rows) VALUES (?,?,?,?)", (iid, owner, now, json.dumps(rows)))
    bad = sum(1 for r in rows if r["problems"])
    return {"import_id": iid, "total": len(rows), "valid": len(rows) - bad, "invalid": bad, "rows": rows}


def confirm(owner, import_id):
    """Create every account of a previewed file in ONE transaction. Refused (ValueError) when any row had a problem or an username was taken in the meantime; then nothing
    is created. -> (rows created, [(username, temporary password)]). The import is used up: confirming again is refused."""
    with appstate.read() as con:
        row = con.execute("SELECT owner, rows FROM roster_imports WHERE import_id = ?", (import_id,)).fetchone()
    if row is None or row["owner"] != owner:
        raise RosterError("That import was not found or has expired. Upload the file again.")
    rows = json.loads(row["rows"])
    if any(r["problems"] for r in rows):
        raise RosterError("Some rows have problems. Fix the file and upload it again; nothing was created.")
    made = auth.backend.create_students([{"username": r["username"], "name": r["name"], "allowed_lectures": r["lectures"]} for r in rows])
    with appstate.txn() as con:
        con.execute("DELETE FROM roster_imports WHERE import_id = ?", (import_id,))
    return rows, made


def passwords_csv(made):
    """The one-time download: username and temporary password per line."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["username", "temporary_password"])
    for username, temp in made:
        w.writerow([username, temp])
    return buf.getvalue()
