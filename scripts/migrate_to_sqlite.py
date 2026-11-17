"""Copy the five old state files into data/app_state.db. Explicit only: nothing in the app ever runs this by itself.

    .venv/bin/python scripts/migrate_to_sqlite.py --dry-run          show what would happen (nothing is written to the real database)
    .venv/bin/python scripts/migrate_to_sqlite.py                    do it
    options: --data-dir DIR (where the old files are; default data/)   --db PATH (default ANATOVISION_APP_STATE_PATH or data/app_state.db)

What it does, in this order:
  1. reads data/flags.jsonl, verified_fixes.jsonl, users.json, question_log.jsonl, settings.json (only the ones that exist). It NEVER edits or deletes them.
  2. a real run first copies them to <data-dir>/archive/pre_sqlite_<date>/ (a second run the same day uses _2, _3 ...).
  3. in ONE transaction it inserts everything (flag #n keeps number n), then reads the tables back and compares the row count and a SHA-256 checksum of the
     content of each table with the old files. Any difference rolls the whole transaction back.
  4. it writes a marker row in schema_version ("migrated_from_json ..."). Production refuses to start while old files exist and the marker is missing.
Safe to run twice: when the marker exists it only re-verifies and prints the table. A dry run does the whole thing on a throw-away database file.
"""
import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import appstate  # noqa: E402

TABLES = ("flags", "verified_fixes", "users", "question_log", "settings")


class MigrationError(RuntimeError):
    pass


def canon(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def read_jsonl(path, strict):
    rows, bad = [], 0
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
            if not isinstance(rec, dict):
                raise ValueError("not an object")
            rows.append(rec)
        except ValueError:
            if strict:
                raise MigrationError(f"{path} line {n} is not valid JSON; fix or remove it first (the file was not changed)")
            bad += 1
    return rows, bad


def norm_users(users):
    """The comparison form of the accounts: a false must_change_password is the same as none."""
    out = {}
    for u, r in users.items():
        r = dict(r)
        if not r.get("must_change_password"):
            r.pop("must_change_password", None)
        out[u] = r
    return out


def load_legacy(data_dir):
    """-> {table: python value} for the files that exist, and notes (bad lines skipped)."""
    old, notes = {}, []
    paths = {name: appstate.legacy_path(name) for name in TABLES}
    if paths["flags"].is_file():
        old["flags"], _ = read_jsonl(paths["flags"], strict=True)
    if paths["verified_fixes"].is_file():
        old["verified_fixes"], _ = read_jsonl(paths["verified_fixes"], strict=True)
    if paths["users"].is_file():
        try:
            users = json.loads(paths["users"].read_text(encoding="utf-8"))
        except ValueError:
            raise MigrationError(f"{paths['users']} is not valid JSON")
        if not isinstance(users, dict):
            raise MigrationError(f"{paths['users']} is not a JSON object of accounts")
        old["users"] = users
    if paths["question_log"].is_file():
        old["question_log"], bad = read_jsonl(paths["question_log"], strict=False)
        if bad:
            notes.append(f"question_log.jsonl: {bad} line(s) were not valid JSON and were skipped (the old reader skipped them too)")
    if paths["settings"].is_file():
        try:
            settings = json.loads(paths["settings"].read_text(encoding="utf-8"))
        except ValueError:
            raise MigrationError(f"{paths['settings']} is not valid JSON")
        old["settings"] = settings if isinstance(settings, dict) else {}
    return old, paths, notes


def old_summary(old):
    return {"flags": (len(old.get("flags", [])), canon(old.get("flags", []))),
            "verified_fixes": (len(old.get("verified_fixes", [])), canon(old.get("verified_fixes", []))),
            "users": (len(old.get("users", {})), canon(norm_users(old.get("users", {})))),
            "question_log": (len(old.get("question_log", [])), canon(old.get("question_log", []))),
            "settings": (len(old.get("settings", {})), canon(old.get("settings", {})))}


def new_summary(con):
    flags = [d for _n, d in appstate.flags_all(con)]
    fixes = appstate.fixes_all(con)
    users = appstate.users_all(con)
    log = appstate.log_all(con)
    settings = appstate.settings_all(con)
    return {"flags": (len(flags), canon(flags)), "verified_fixes": (len(fixes), canon(fixes)), "users": (len(users), canon(norm_users(users))),
            "question_log": (len(log), canon(log)), "settings": (len(settings), canon(settings))}


def insert_all(con, old):
    notes = []
    for n, f in enumerate(old.get("flags", []), 1):
        key = f.get("key")
        dup = key is not None and con.execute("SELECT 1 FROM flags WHERE key = ?", (key,)).fetchone()
        if dup:
            notes.append(f"flag #{n}: the key was already used by an earlier flag, so its key column is empty (the content is kept as it was)")
            key = None
        con.execute("INSERT INTO flags (id, key, type, status, ts, data) VALUES (?,?,?,?,?,?)", (n, key, f.get("type"), f.get("status"), f.get("ts"), appstate.j(f)))
    for fix in old.get("verified_fixes", []):
        if "id" not in fix:
            raise MigrationError("a verified fix has no id")
        appstate.fix_insert(con, fix)
    for username, rec in old.get("users", {}).items():
        appstate.user_put(con, username, rec)
    for e in old.get("question_log", []):
        appstate.log_insert(con, e)
    for k, v in old.get("settings", {}).items():
        appstate.settings_put(con, k, v)
    appstate.bump(con, "users")
    appstate.bump(con, "fixes")
    return notes


def target_has_rows(con):
    return {t: con.execute(f"SELECT count(*) AS c FROM {t}").fetchone()["c"] for t in TABLES}


def migrate(data_dir=None, db_path=None, dry_run=False, today=None):
    """-> {"status": "migrated"|"already_migrated"|"dry_run", "rows": [(table, old_count, new_count, old_sum, new_sum, ok)], "notes": [...], "backup": path|None}.
    Raises MigrationError (nothing was changed) on any problem."""
    data_dir = Path(data_dir) if data_dir else Path(appstate.LEGACY_DIR)
    real_db, real_legacy = appstate.DB_PATH, appstate.LEGACY_DIR
    appstate.LEGACY_DIR = data_dir
    if db_path:
        appstate.DB_PATH = Path(db_path)
    scratch = None
    try:
        old, paths, notes = load_legacy(data_dir)
        if not old:
            raise MigrationError(f"No old state files found in {data_dir}. Nothing to migrate.")
        if dry_run:
            scratch = Path(tempfile.mkdtemp(prefix="migrate_dry_run_"))
            appstate.DB_PATH = scratch / "app_state.db"
        elif appstate.migrated():
            with appstate.read() as con:
                new = new_summary(con)
            r = report("already_migrated", old, new, notes + ["The migration marker is already in the database: nothing was changed. Row counts may be higher than "
                                                              "in the old files because the app has run since."], None)
            r["rows"] = [(t, a, b, sa, sb, b >= a) for t, a, b, sa, sb, _ok in r["rows"]]        # more rows now is expected; fewer would be a problem
            return r
        backup = None
        if not dry_run:
            backup = backup_originals(paths, data_dir, today)
        with appstate.txn() as con:
            have = target_has_rows(con)
            if any(have.values()) and not dry_run:
                raise MigrationError("The new database already holds rows without a migration marker " + str({k: v for k, v in have.items() if v})
                                     + ". Inspect it (it may have been used since the app was started). To start clean, move data/app_state.db away and run this again.")
            notes += insert_all(con, old)
            new = new_summary(con)
            problems = [t for t in TABLES if t in old and (old_summary(old)[t] != new[t])]
            if problems:
                raise MigrationError("Verification failed for: " + ", ".join(problems) + ". Nothing was written (rolled back).")
            if not dry_run:
                counts = ",".join(f"{t}={new[t][0]}" for t in TABLES)
                con.execute("INSERT INTO schema_version (version, applied, note) VALUES (?,?,?)",
                            (appstate.SCHEMA_VERSION, appstate.now_iso(), f"{appstate.MIGRATION_NOTE} {counts}"))
        return report("dry_run" if dry_run else "migrated", old, new, notes, backup)
    finally:
        appstate.DB_PATH, appstate.LEGACY_DIR = real_db, real_legacy
        appstate.forget_readers()
        if scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def report(status, old, new, notes, backup):
    summary = old_summary(old)
    rows = [(t, summary[t][0], new[t][0], summary[t][1], new[t][1], summary[t] == new[t]) for t in TABLES]
    return {"status": status, "rows": rows, "notes": notes, "backup": str(backup) if backup else None}


def backup_originals(paths, data_dir, today=None):
    stamp = (today or date.today()).isoformat()
    base = Path(data_dir) / "archive"
    dest, n = base / f"pre_sqlite_{stamp}", 1
    while dest.exists():
        n += 1
        dest = base / f"pre_sqlite_{stamp}_{n}"
    dest.mkdir(parents=True)
    for p in paths.values():
        if p.is_file():
            shutil.copy2(p, dest / p.name)                       # a copy: the originals stay exactly where they are
    return dest


def print_report(r):
    print(f"\nstatus: {r['status']}")
    print(f"{'table':<16}{'old rows':>10}{'new rows':>10}  {'checksum old':<14}{'checksum new':<14}ok")
    for t, a, b, sa, sb, ok in r["rows"]:
        print(f"{t:<16}{a:>10}{b:>10}  {sa[:12]:<14}{sb[:12]:<14}{'yes' if ok else 'NO'}")
    for n in r["notes"]:
        print("note:", n)
    if r["backup"]:
        print("originals copied to:", r["backup"], "(the originals themselves were not touched)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--db", default=None)
    args = ap.parse_args(argv)
    try:
        r = migrate(args.data_dir, args.db, args.dry_run)
    except MigrationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print_report(r)
    return 0 if all(row[5] for row in r["rows"] if row[1] or row[2]) else 2


if __name__ == "__main__":
    sys.exit(main())
