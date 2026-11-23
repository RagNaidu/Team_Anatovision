"""Demo-grade accounts: roles (professor, student), salted scrypt password hashes, per-student lecture grants.

NOT production security. Accounts live in the `users` table of data/app_state.db (src/appstate.py; they used to be in data/users.json, which is now only
read by scripts/migrate_to_sqlite.py) and the web app trusts the Python process it runs in. A real deployment needs UB single sign-on. What this does do properly:
  * passwords are never stored: only a random salt and an scrypt hash (hashlib.scrypt), compared in constant time;
  * a student's lecture grants are re-read whenever the table's change counter moves (in every worker), so a change by the professor applies at once;
  * the grants are enforced in the search layer (Searcher.search(allowed_lectures=...)), not only in the UI.

First run: seeds one professor and two sample students. The professor's password comes from DEMO_PROFESSOR_PASSWORD, or a
random one is generated and printed ONCE to the terminal that started the app (it is not written anywhere else). Sample
students use DEMO_STUDENT_PASSWORD or a generated password, printed once in the same way. Sample students start with
access to no lectures.
"""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from src import appstate

ROOT = Path(__file__).resolve().parents[1]
USERS_PATH = Path(os.environ.get("ANATOVISION_USERS_PATH") or ROOT / "data" / "users.json")      # the OLD accounts file: only scripts/migrate_to_sqlite.py reads it
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}
MIN_PASSWORD = 10
PASSWORD_RULES = (f"At least {MIN_PASSWORD} characters.", "Not the same as the username.",
                  "Not only spaces. Type it twice to confirm.")
ROLES = ("professor", "student")
DEMO_USERNAMES = ("inglis", "student1", "student2")        # the accounts ensure_seed creates in development; never in production
MAX_FAILS, LOCK_SECONDS = 5, 300


class _FailsView:
    """The login-failure counters live in app_state.db (table login_fails), shared by every worker and kept over a restart. This object is only what older code and
    tests call to reset them: `_fails.clear()` deletes the rows of this prefix ("user:" for usernames, "ip:" for client addresses)."""

    def __init__(self, prefix):
        self.prefix = prefix

    def clear(self):
        with appstate.txn() as con:
            con.execute("DELETE FROM login_fails WHERE key LIKE ?", (self.prefix + "%",))


_fails = _FailsView("user:")


def fail_count(key, now, window=LOCK_SECONDS):
    """Recent failures recorded under `key` (the window slides; older rows are dropped when a new failure is written)."""
    with appstate.read() as con:
        return con.execute("SELECT count(*) AS c FROM login_fails WHERE key = ? AND ts > ?", (key, now - window)).fetchone()["c"]


def record_fail(key, now):
    with appstate.txn() as con:
        con.execute("DELETE FROM login_fails WHERE ts < ?", (now - 3600,))
        con.execute("INSERT INTO login_fails (key, ts) VALUES (?, ?)", (key, now))


def clear_fails(key):
    with appstate.txn() as con:
        con.execute("DELETE FROM login_fails WHERE key = ?", (key,))


def demo_mode():
    """The 'demo login, not production security' notice is shown only while ANATOVISION_DEMO is on (default: on)."""
    return os.environ.get("ANATOVISION_DEMO", "1").strip().lower() not in ("0", "false", "no", "off")


def check_password_rules(password, confirm=None, username=""):
    """Raise ValueError with a clear message if the password breaks a rule. The message never contains the password."""
    if password is None or not password.strip():
        raise ValueError("Type a password.")
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"The password is too short: it needs at least {MIN_PASSWORD} characters "
                         f"(you typed {len(password)}).")
    if username and password.strip().lower() == username.strip().lower():
        raise ValueError("The password must not be the same as the username.")
    if confirm is not None and password != confirm:
        raise ValueError("The two passwords do not match. Type the same password in both boxes.")


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, **SCRYPT)
    return salt.hex(), digest.hex()


def check_password(password, salt_hex, hash_hex):
    digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), **SCRYPT)
    return hmac.compare_digest(digest.hex(), hash_hex)


def load_users():
    """{username: record} of every account, a fresh copy (callers may edit it). Prefer update_users() for a change: it is one transaction."""
    with appstate.read() as con:
        return appstate.users_all(con)


def save_users(users):
    """Make the accounts equal to `users` (a dict), in one transaction. Used by the seeding code and by tests; a change to one account uses
    update_users() or the specific functions below, which never overwrite other accounts."""
    with appstate.txn() as con:
        appstate.users_replace(con, users)


def update_users(mutator):
    """mutator(users dict) edits the accounts in place (it may add, change or remove); only what changed is written, in ONE write transaction, so a change made
    at the same moment by someone else is not lost. -> the usernames that were added, changed or removed."""
    with appstate.txn() as con:
        users = appstate.users_all(con)
        before = {u: json.dumps(r, sort_keys=True) for u, r in users.items()}
        mutator(users)
        touched = []
        for u in [u for u in before if u not in users]:
            appstate.user_delete(con, u)
            touched.append(u)
        for u, r in users.items():
            if u not in before or json.dumps(r, sort_keys=True) != before[u]:
                appstate.user_put(con, u, r)
                touched.append(u)
        return touched


def dump_users(path):
    """Write the accounts to a JSON file (a backup copy; mode 0600)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(load_users(), indent=2), encoding="utf-8")
    os.chmod(path, 0o600)


def new_record(name, role, password, allowed_lectures=()):
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    check_password_rules(password)
    salt, digest = hash_password(password)
    return {"name": name, "role": role, "salt": salt, "hash": digest,
            "allowed_lectures": [] if role == "professor" else sorted(set(allowed_lectures))}


def public(username, record):
    """The record without the salt and hash: the only form that goes to the UI."""
    return {"username": username, "name": record["name"], "role": record["role"],
            "allowed_lectures": list(record.get("allowed_lectures", [])), "must_change_password": bool(record.get("must_change_password"))}


_cache = {"key": None, "users": {}}
_cache_lock = threading.Lock()


def _users_snapshot():
    """Every account, from memory. Reloaded only when the users table's change counter moved (a password change, a grant, a new or removed account made by
    anyone, in any worker): one tiny indexed read per request instead of a parse. Read-only: do not change what it returns."""
    key = (str(appstate.DB_PATH), appstate.counter("users"))
    with _cache_lock:
        if _cache["key"] != key:
            _cache["users"] = load_users()
            _cache["key"] = key
        return _cache["users"]


def get_user(username):
    """The public form of one account. Called on every authenticated request (including the progress polls)."""
    record = _users_snapshot().get(username)
    return public(username, record) if record else None


def _say(text):
    print(text, flush=True)


class SeedError(RuntimeError):
    """Production has no accounts and no bootstrap account was given. str(exc) says what to set; it never contains a password."""


def _production():
    return (os.environ.get("APP_ENV") or "development").strip().lower() == "production"


def _seed_production():
    """APP_ENV=production never creates demo accounts and never prints a password. The first start needs ONE professor account from the
    environment: BOOTSTRAP_PROFESSOR_USERNAME and BOOTSTRAP_PROFESSOR_PASSWORD (checked by the password rules). The professor adds students in
    the app. Remove both variables after the first start."""
    username = (os.environ.get("BOOTSTRAP_PROFESSOR_USERNAME") or "").strip()
    password = os.environ.get("BOOTSTRAP_PROFESSOR_PASSWORD") or ""
    if not username or not password:
        raise SeedError("There are no accounts yet and APP_ENV=production creates no demo accounts. Set BOOTSTRAP_PROFESSOR_USERNAME and "
                        "BOOTSTRAP_PROFESSOR_PASSWORD (at least 10 characters) for the first start, start once, then remove both variables.")
    try:
        check_password_rules(password, username=username)
    except ValueError as exc:                           # name the variable, never echo its value
        raise SeedError(f"BOOTSTRAP_PROFESSOR_PASSWORD is not usable: {exc}") from None
    with appstate.txn() as con:
        if con.execute("SELECT 1 FROM users LIMIT 1").fetchone():              # another worker seeded at the same moment
            return False
        appstate.user_put(con, username, new_record(username, "professor", password))
    return True


def has_users():
    with appstate.read() as con:
        return bool(con.execute("SELECT 1 FROM users LIMIT 1").fetchone())


def ensure_seed(announce=_say):
    """Create the first accounts if there are none. Returns True if it seeded.
    Development: demo accounts, passwords printed once. Production: one professor from BOOTSTRAP_PROFESSOR_*, nothing printed (see above).
    If the accounts still sit in the OLD data/users.json (not migrated yet) nothing is seeded: the operator must run scripts/migrate_to_sqlite.py."""
    if has_users():
        return False
    if appstate.legacy_problem() and any(n == "users" for n, _p in appstate.legacy_files()):
        import logging
        logging.getLogger("anatovision.startup").warning('{"event": "legacy_users_not_migrated", "advice": "run scripts/migrate_to_sqlite.py"}')
        return False
    if _production():
        return _seed_production()
    given_prof, given_stud = os.environ.get("DEMO_PROFESSOR_PASSWORD"), os.environ.get("DEMO_STUDENT_PASSWORD")
    for var, given in (("DEMO_PROFESSOR_PASSWORD", given_prof), ("DEMO_STUDENT_PASSWORD", given_stud)):
        if given:
            try:
                check_password_rules(given)
            except ValueError as exc:                 # name the variable, never echo its value
                raise ValueError(f"{var} is not usable: {exc}") from None
    prof_pw = given_prof or secrets.token_urlsafe(9)
    stud_pw = given_stud or secrets.token_urlsafe(9)
    users = {"inglis": new_record("Dr. Inglis", "professor", prof_pw),
             "student1": new_record("Student One", "student", stud_pw),
             "student2": new_record("Student Two", "student", stud_pw)}
    with appstate.txn() as con:
        if con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return False
        appstate.users_replace(con, users)
    lines = ["", "AnatoVision: first run, demo accounts created in " + str(appstate.DB_PATH)]
    lines.append("  professor  inglis     password: " + ("(from DEMO_PROFESSOR_PASSWORD)" if given_prof else prof_pw))
    lines.append("  students   student1, student2   password: " + ("(from DEMO_STUDENT_PASSWORD)" if given_stud else stud_pw))
    lines += ["  Shown once. Not stored anywhere else. Demo login only, not production security.", ""]
    announce("\n".join(lines))
    return True


def locked(username, now=None):
    """5 failures for one username in 5 minutes. The counters are in the database: every worker sees them and a restart does not reset them."""
    now = now if now is not None else time.time()
    return fail_count("user:" + username, now) >= MAX_FAILS


def authenticate(username, password, now=None):
    """-> public user dict, or None. Takes the same time for unknown users (no username probing), locks after 5 failures."""
    username = (username or "").strip()
    if locked(username, now):
        return None
    with appstate.read() as con:
        record = appstate.user_get(con, username)
    if record is None:
        check_password(password or "", "00" * 16, "00" * 32)       # equal work for unknown names
        ok = False
    else:
        ok = check_password(password or "", record["salt"], record["hash"])
    if not ok:
        record_fail("user:" + username, now if now is not None else time.time())
        return None
    clear_fails("user:" + username)
    return public(username, record)


def students():
    return [(u, r) for u, r in load_users().items() if r["role"] == "student"]


def set_allowed_lectures(username, lectures):
    with appstate.txn() as con:
        rec = appstate.user_get(con, username)
        if rec is None or rec["role"] != "student":
            raise ValueError(f"{username} is not a student account")
        rec["allowed_lectures"] = sorted(set(lectures))
        appstate.user_put(con, username, rec)


def add_student(username, name, password, confirm=None):
    username = username.strip()
    if not username or not username.replace("_", "").replace("-", "").replace(".", "").isalnum():
        raise ValueError("the username may use letters, digits, '-', '_' and '.' only")
    check_password_rules(password, confirm, username)
    record = new_record(name.strip() or username, "student", password)
    with appstate.txn() as con:
        if appstate.user_get(con, username) is not None:
            raise ValueError(f"{username} already exists")
        appstate.user_put(con, username, record)


# ---- temporary passwords, the forced change, bulk creation ------------------------------------------------------------------------------------
READABLE_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"        # a-z without l and o, digits 2-9: nothing that looks like another character (no 0/O, 1/l/I, no _)
READABLE_LENGTH = 10


def new_temporary_password():
    """A one-time password for a new or reset account. Never stored, never logged.
    TEMP_PASSWORD_STYLE=urlsafe (default): 12 URL-safe characters.
    TEMP_PASSWORD_STYLE=readable: 10 characters from READABLE_ALPHABET grouped xxxxx-xxxxx (11 typed characters; meets the 10-character rule), for passwords typed from a printed slip."""
    if (os.environ.get("TEMP_PASSWORD_STYLE") or "urlsafe").strip().lower() == "readable":
        chars = "".join(secrets.choice(READABLE_ALPHABET) for _ in range(READABLE_LENGTH))
        return chars[:5] + "-" + chars[5:]
    return secrets.token_urlsafe(9)


class ForcedChangeNotAllowed(ValueError):
    """The account is not waiting for its first password change, so the shortcut (no current password) does not apply."""


def set_password_forced(username, new, now=None):
    """The forced first-login change: the account has must_change_password (a temporary password from a bootstrap, a class list or a reset), the user is signed in, and they
    choose their own password WITHOUT typing the temporary one. Refused (ForcedChangeNotAllowed) when the flag is not set, so a voluntary change still needs the current
    password. The per-account lockout applies, the password rules apply, and the new password must differ from the temporary one (compared with the stored hash).
    The flag is cleared in the same transaction. The caller rotates the session."""
    now = now if now is not None else time.time()
    if locked(username, now):
        raise ValueError("Too many attempts. Wait a few minutes and try again.")
    with appstate.read() as con:
        rec = appstate.user_get(con, username)
    if rec is None or not rec.get("must_change_password"):
        raise ForcedChangeNotAllowed("Enter your current password.")
    check_password_rules(new, username=username)
    if check_password(new, rec["salt"], rec["hash"]):
        raise ValueError("The new password must be different from the temporary one.")
    salt, digest = hash_password(new)                        # scrypt runs before the write transaction opens
    with appstate.txn() as con:
        cur = appstate.user_get(con, username)
        if cur is None or not cur.get("must_change_password"):
            raise ForcedChangeNotAllowed("Enter your current password.")
        if cur["hash"] != rec["hash"]:
            raise ValueError("The password was changed in the meantime. Sign in again.")
        cur["salt"], cur["hash"] = salt, digest
        cur.pop("must_change_password", None)
        appstate.user_put(con, username, cur)


def change_password(username, current, new, now=None):
    """A signed-in user changes their OWN password. The current password must be right (a wrong one counts as a failed login: the same lockout applies), the new one
    must pass the password rules and differ from the current one. The must-change flag is cleared in the same transaction. Raises ValueError with a message
    that never contains a password. The caller ends the user's other sessions."""
    now = now if now is not None else time.time()
    if locked(username, now):
        raise ValueError("Too many attempts. Wait a few minutes and try again.")
    if authenticate(username, current, now) is None:
        raise ValueError("The current password is not right.")
    check_password_rules(new, username=username)
    if new == current:
        raise ValueError("The new password must be different from the current one.")
    with appstate.txn() as con:
        rec = appstate.user_get(con, username)
        if rec is None:
            raise ValueError(f"no account {username}")
        rec["salt"], rec["hash"] = hash_password(new)
        rec.pop("must_change_password", None)
        appstate.user_put(con, username, rec)


def reset_password(username):
    """A professor resets a STUDENT's password: a new one-time password (returned once, never stored) and must_change_password on. -> the temporary password."""
    temp = new_temporary_password()
    salt, digest = hash_password(temp)                       # hashed before the transaction: scrypt is slow and must not hold the write lock
    with appstate.txn() as con:
        rec = appstate.user_get(con, username)
        if rec is None or rec["role"] != "student":
            raise ValueError(f"{username} is not a student account")
        rec["salt"], rec["hash"], rec["must_change_password"] = salt, digest, True
        appstate.user_put(con, username, rec)
    clear_fails("user:" + username)
    return temp


def create_students(rows):
    """rows: [{"username", "name", "allowed_lectures"}]. Creates every account in ONE transaction, each with its own one-time password and must_change_password on.
    If any username already exists nothing is created (ValueError). -> [(username, temporary password)] (returned to the caller once; only hashes are stored)."""
    made = []
    for r in rows:                                           # the slow part (scrypt) runs before the write transaction opens
        temp = new_temporary_password()
        rec = {"name": (r.get("name") or r["username"]).strip(), "role": "student", "allowed_lectures": sorted(set(r.get("allowed_lectures") or [])),
               "must_change_password": True}
        rec["salt"], rec["hash"] = hash_password(temp)
        made.append((r["username"], rec, temp))
    with appstate.txn() as con:
        taken = [u for u, _rec, _t in made if appstate.user_get(con, u) is not None]
        if taken:
            raise ValueError("These usernames already exist: " + ", ".join(taken))
        for username, rec, _t in made:
            appstate.user_put(con, username, rec)
    return [(u, t) for u, _rec, t in made]


# ---- the adapter: everything the web app needs from an account system ---------------------------------------------------------------------------------
class AuthBackend:
    """What the API asks of an account system. LocalAuth (below) is the database of this app; the later UB single sign-on replaces `backend` with a class that has
    these same methods, and nothing else in the API changes."""

    def authenticate(self, username, password, now=None):
        raise NotImplementedError

    def get_user(self, username):
        raise NotImplementedError

    def change_password(self, username, current, new):
        raise NotImplementedError

    def set_password_forced(self, username, new):
        raise NotImplementedError

    def reset_password(self, username):
        raise NotImplementedError

    def create_students(self, rows):
        raise NotImplementedError


class LocalAuth(AuthBackend):
    def authenticate(self, username, password, now=None):
        return authenticate(username, password, now)

    def get_user(self, username):
        return get_user(username)

    def change_password(self, username, current, new):
        return change_password(username, current, new)

    def set_password_forced(self, username, new):
        return set_password_forced(username, new)

    def reset_password(self, username):
        return reset_password(username)

    def create_students(self, rows):
        return create_students(rows)


backend = LocalAuth()


def set_password(username, password, confirm=None):
    with appstate.txn() as con:
        rec = appstate.user_get(con, username)
        if rec is None:
            raise ValueError(f"no account {username}")
        check_password_rules(password, confirm, username)
        rec["salt"], rec["hash"] = hash_password(password)
        appstate.user_put(con, username, rec)


# ---- command line: python -m src.auth remove-demo | create-professor <username> --password-env VAR ----------------------------------------
def remove_demo():
    """Delete the demo accounts (DEMO_USERNAMES). -> the usernames removed. Refuses to leave the table without any professor. One transaction."""
    with appstate.txn() as con:
        users = appstate.users_all(con)
        gone = [u for u in DEMO_USERNAMES if u in users]
        left = {u: r for u, r in users.items() if u not in gone}
        if gone and not any(r.get("role") == "professor" for r in left.values()):
            raise ValueError("That would leave no professor account. Create the real professor first: "
                             "python -m src.auth create-professor <username> --password-env <VAR>")
        for u in gone:
            appstate.user_delete(con, u)
    return gone


def create_professor(username, password, name=""):
    """Add a professor account. The password is checked by the password rules; an existing username is refused (no silent overwrite)."""
    username = (username or "").strip()
    if not username or not username.replace("_", "").replace("-", "").replace(".", "").isalnum():
        raise ValueError("the username may use letters, digits, '-', '_' and '.' only")
    check_password_rules(password, username=username)
    record = new_record((name or username).strip(), "professor", password)
    with appstate.txn() as con:
        if appstate.user_get(con, username) is not None:
            raise ValueError(f"{username} already exists")
        appstate.user_put(con, username, record)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m src.auth", description="Account maintenance. Passwords are read from an environment variable and never printed.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("remove-demo", help="delete the demo accounts " + ", ".join(DEMO_USERNAMES))
    cp = sub.add_parser("create-professor", help="create a professor account")
    cp.add_argument("username")
    cp.add_argument("--password-env", required=True, metavar="VAR", help="name of the environment variable that holds the password")
    cp.add_argument("--name", default="", help="display name (default: the username)")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "remove-demo":
            gone = remove_demo()
            _say("Removed: " + ", ".join(gone) if gone else "No demo accounts found.")
        else:
            password = os.environ.get(args.password_env) or ""
            if not password:
                raise ValueError(f"the environment variable {args.password_env} is not set")
            create_professor(args.username, password, args.name)
            _say(f"Created professor account {args.username.strip()}.")
    except ValueError as exc:
        _say(f"Error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
