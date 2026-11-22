"""Create student accounts from a class list, inside the container, with the SAME checks as the website's import (src/roster.py).

  docker compose exec -T backend python tools/roster_import.py --check   < class.csv                   # preview only: creates nothing
  docker compose exec -T backend python tools/roster_import.py           < class.csv > passwords.csv    # creates the accounts

CSV columns: username (required), name, lectures (lecture ids separated by ";").  Up to 300 rows per file.
The temporary passwords are written ONLY to standard output (redirect it to a file you keep private, hand each student theirs, then delete the file). They are not stored,
logged or echoed anywhere else; each student must choose a new password at the first sign-in. Problems are listed on standard error and nothing is created.
"""
import sys

sys.path.insert(0, "/app")


def main(argv):
    from app_api import catalog
    from src import roster
    data = sys.stdin.buffer.read(roster.MAX_BYTES + 1)
    try:
        preview = roster.preview("cli-roster-import", data, catalog.lecture_title)
    except roster.RosterError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    bad = [r for r in preview["rows"] if r["problems"]]
    print(f"{preview['total']} rows: {preview['valid']} ready, {preview['invalid']} with problems.", file=sys.stderr)
    for r in bad:
        print(f"  line {r['row']} ({r['username'] or 'no username'}): {' '.join(r['problems'])}", file=sys.stderr)
    if bad or "--check" in argv:
        print("Nothing was created." if bad else "Check only: nothing was created.", file=sys.stderr)
        return 1 if bad else 0
    try:
        rows, made = roster.confirm("cli-roster-import", preview["import_id"])
    except (roster.RosterError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(roster.passwords_csv(made))
    print(f"Created {len(made)} accounts. The passwords are on standard output only.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
