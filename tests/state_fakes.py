"""Test helpers for the application state database (src/appstate.py): put rows in without going through the production functions."""
from src import appstate


def seed_flags(flags):
    """Insert flag dicts in order (flag #n = the n-th one). A flag's own `key` is its dedupe key."""
    with appstate.txn() as con:
        for f in flags:
            appstate.flag_insert(con, f, f.get("key"))


def seed_fixes(fixes):
    with appstate.txn() as con:
        for f in fixes:
            appstate.fix_insert(con, f)
        appstate.bump(con, "fixes")
