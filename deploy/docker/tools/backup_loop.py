"""Nightly online-safe backup of every SQLite file in /data (the "backup" container; no host cron).

Uses sqlite3's backup API (the same as the `.backup` shell command): it copies a consistent snapshot while the app keeps writing (WAL mode), so no stop is needed.
Writes /data/backups/<YYYYmmdd-HHMMSS>/<relative path>.db (verified with PRAGMA integrity_check), keeps the newest BACKUP_KEEP (14) folders.
Not copied: the search index (rebuildable from the notes, and not a *.db file), /data/backups itself.

  python backup_loop.py            run forever: one backup a day at BACKUP_HOUR_UTC (default 7 UTC = 3 AM US Eastern in summer)
  python backup_loop.py --once     one backup now, then exit (also: docker compose exec backup python /app/tools/backup_loop.py --once)
  python backup_loop.py --check    exit 0 when the loop is alive (the container healthcheck)
Env: DATA_DIR (/data), BACKUP_HOUR_UTC (7), BACKUP_KEEP (14).  Logs one JSON line per backup: counts and sizes only, never a row.
"""
import datetime
import json
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

DATA = Path(os.environ.get("DATA_DIR") or "/data")
ALIVE = Path(os.environ.get("BACKUP_ALIVE_FILE") or "/tmp/backup_loop.alive")
STAMP = "%Y%m%d-%H%M%S"


def say(event, **kw):
    print(json.dumps({"event": event, **kw}), flush=True)


def keep_count():
    try:
        return max(1, int(os.environ.get("BACKUP_KEEP") or 14))
    except ValueError:
        return 14


def hour_utc():
    try:
        return min(23, max(0, int(os.environ.get("BACKUP_HOUR_UTC") or 7)))
    except ValueError:
        return 7


def databases(data=DATA):
    """Every *.db under data, except the backups themselves."""
    out = []
    for p in sorted(Path(data).rglob("*.db")):
        if "backups" in p.relative_to(data).parts or not p.is_file() or p.is_symlink():
            continue
        out.append(p)
    return out


def backup_one(src, dst):
    """Consistent copy of one database, then check the copy."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30)
    try:
        target = sqlite3.connect(str(dst))
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    check = sqlite3.connect(f"file:{dst}?mode=ro", uri=True)
    try:
        result = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if result != "ok":
        raise sqlite3.DatabaseError("integrity_check on the copy: " + str(result)[:80])


def run_backup(data=DATA, now=None):
    """-> {"folder", "ok": [names], "failed": [[name, error type]], "bytes"}. A failed file does not stop the others; the folder is kept so what worked is not lost."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    root = Path(data) / "backups"
    folder = root / now.strftime(STAMP)
    ok, failed, size = [], [], 0
    for src in databases(data):
        rel = src.relative_to(data)
        try:
            backup_one(src, folder / rel)
            ok.append(str(rel))
            size += (folder / rel).stat().st_size
        except (sqlite3.Error, OSError) as exc:
            failed.append([str(rel), type(exc).__name__])
    prune(root)
    return {"folder": str(folder), "ok": ok, "failed": failed, "bytes": size}


def prune(root, keep=None):
    keep = keep or keep_count()
    if not root.exists():
        return []
    folders = sorted(p for p in root.iterdir() if p.is_dir())
    gone = folders[:-keep] if len(folders) > keep else []
    for p in gone:
        shutil.rmtree(p, ignore_errors=True)
    return [p.name for p in gone]


def seconds_until(hour, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    nxt = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if nxt <= now:
        nxt += datetime.timedelta(days=1)
    return (nxt - now).total_seconds()


def beat():
    try:
        ALIVE.write_text(str(time.time()))
    except OSError:
        pass


def check(max_age=300):
    try:
        return time.time() - float(ALIVE.read_text()) < max_age
    except (OSError, ValueError):
        return False


def main(argv):
    if "--check" in argv:
        return 0 if check() else 1
    if "--once" in argv:
        r = run_backup()
        say("backup", files=len(r["ok"]), failed=r["failed"], bytes=r["bytes"], folder=r["folder"])
        return 1 if r["failed"] else 0
    say("backup_loop_started", hour_utc=hour_utc(), keep=keep_count())
    wait = seconds_until(hour_utc())
    while True:
        beat()
        if wait <= 0:
            r = run_backup()
            say("backup", files=len(r["ok"]), failed=r["failed"], bytes=r["bytes"], folder=r["folder"])
            wait = seconds_until(hour_utc()) + 1
        step = min(60, wait)
        time.sleep(step)
        wait -= step


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
