"""A pseudonymised export of the question log for evaluation.

    EVAL_EXPORT_SALT=<a secret you keep> .venv/bin/python scripts/export_eval_log.py --out reports/eval_log.jsonl [--since 2026-11-01] [--include-guide]

Each output line has ONLY: user (a salted hash of the username, 16 hex characters), ts, question, mode and grade. Everything else in the log (real usernames, costs,
lectures, answer details, URLs, previews by professors) is dropped. The salt comes from the environment, is never printed or written, and the same salt gives the
same pseudonym for the same student (so one student's questions can be grouped); a different salt gives different ones. Question TEXT is kept as typed: a student who
types their own name into a question is not detectable here, so review the file before it leaves the machine.
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import usage  # noqa: E402

FIELDS = ("user", "ts", "question", "mode", "grade")


def pseudonym(username, salt):
    return hashlib.sha256((salt + "\x00" + (username or "")).encode("utf-8")).hexdigest()[:16]


def export(salt, entries, include_guide=False):
    """-> list of dicts with exactly FIELDS. Only students' own questions (chat_answer; guide steps with --include-guide); a professor's preview is never exported."""
    kinds = {"chat_answer"} | ({"guide_step"} if include_guide else set())
    out = []
    for e in entries:
        if usage.kind_of(e) not in kinds or not e.get("question"):
            continue
        out.append({"user": pseudonym(e.get("user", ""), salt), "ts": e.get("ts", ""), "question": e["question"], "mode": e.get("mode", ""),
                    "grade": e.get("grade", "off" if e.get("status") in ("answered", "access_limited") else "")})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--since", default=None, help="ISO date: only entries from then on")
    ap.add_argument("--include-guide", action="store_true")
    args = ap.parse_args(argv)
    salt = os.environ.get("EVAL_EXPORT_SALT") or ""
    if len(salt) < 8:
        print("error: set EVAL_EXPORT_SALT (at least 8 characters, kept secret) in the environment.", file=sys.stderr)
        return 2
    rows = export(salt, usage.read_log(args.since), args.include_guide)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    os.chmod(out, 0o600)
    print(f"wrote {len(rows)} line(s) to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
