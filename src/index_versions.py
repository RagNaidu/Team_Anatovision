"""Versioned search index with an atomic pointer.

data/index is a SYMLINK to data/index_versions/v<N> (the "pointer"). A publish builds the new index in a directory that does not have its final name yet
(v<N>.building), renames it to v<N> only when it is complete, and then replaces the pointer with ONE os.replace of a new symlink: a reader that opens
data/index/chunks.jsonl or data/index/chroma sees either the old complete version or the new complete one, never a half-built directory. The last
KEEP_OLD (2) older versions are kept for rollback; older ones are deleted. The active number is also stored in app_state.db (versions row "index"), which is how
every worker notices a change: it compares that number at most every INDEX_CHECK_SECONDS (10) on a request and reloads its searcher when it moved.

    ensure_layout(index_dir)      turn a plain data/index directory into v1 + the pointer (done once, at startup, before any request is served)
    next_slot(index_dir)          -> (N, Path "<versions>/v<N>.building") for the next build
    activate(index_dir, N)        rename the building dir to v<N>, switch the pointer, store N, delete versions that are too old
    rollback(index_dir)           point at the previous version (the one a publish replaced)
    active_number(index_dir)      the number the pointer names (None for a plain directory)
"""
import fcntl
import os
import re
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

KEEP_OLD = 2
NAME = re.compile(r"^v(\d+)$")


def versions_dir(index_dir):
    index_dir = Path(index_dir)
    return index_dir.with_name(index_dir.name + "_versions")


@contextmanager
def _lock(index_dir):
    """One process at a time may change the layout (a second worker waits)."""
    index_dir = Path(index_dir)
    index_dir.parent.mkdir(parents=True, exist_ok=True)
    with open(index_dir.with_name(index_dir.name + ".lock"), "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def numbers(index_dir):
    vd = versions_dir(index_dir)
    if not vd.is_dir():
        return []
    return sorted(int(m.group(1)) for p in vd.iterdir() if (m := NAME.match(p.name)) and p.is_dir())


def active_number(index_dir):
    index_dir = Path(index_dir)
    if not index_dir.is_symlink():
        return None
    m = NAME.match(os.path.basename(os.readlink(index_dir)))
    return int(m.group(1)) if m else None


def _point(index_dir, n):
    """Make data/index point at v<n>: create a temporary symlink and os.replace it over the pointer (atomic on POSIX)."""
    index_dir = Path(index_dir)
    tmp = index_dir.with_name(f"{index_dir.name}.ptr-{os.getpid()}-{time.time_ns()}")
    os.symlink(os.path.join(versions_dir(index_dir).name, f"v{n}"), tmp)            # relative target: the whole data folder can move
    os.replace(tmp, index_dir)


def _store(n):
    """The active number in app_state.db (best effort: the pointer, not the number, is the truth a reader follows)."""
    try:
        from src import appstate
        with appstate.txn() as con:
            con.execute("INSERT INTO versions (name, n) VALUES ('index', ?) ON CONFLICT(name) DO UPDATE SET n = excluded.n", (n,))
    except Exception:
        pass


def stored_number():
    from src import appstate
    return appstate.counter("index")


def ensure_layout(index_dir):
    """A plain directory becomes versions/v1 + the pointer. Run it when no request is being served (startup); it is a no-op for an existing pointer or a missing dir.
    -> the active number, or None when there is no index yet."""
    index_dir = Path(index_dir)
    with _lock(index_dir):
        if index_dir.is_symlink():
            n = active_number(index_dir)
            if n is not None and stored_number() != n:
                _store(n)
            return n
        if not index_dir.exists():
            return None
        vd = versions_dir(index_dir)
        vd.mkdir(parents=True, exist_ok=True)
        n = (max(numbers(index_dir)) + 1) if numbers(index_dir) else 1
        os.rename(index_dir, vd / f"v{n}")            # same folder tree: an instant rename. The gap before the pointer exists is why this runs only at startup
        _point(index_dir, n)
        _store(n)
        return n


def next_slot(index_dir):
    vd = versions_dir(index_dir)
    vd.mkdir(parents=True, exist_ok=True)
    n = (max(numbers(index_dir)) + 1) if numbers(index_dir) else 1
    return n, vd / f"v{n}.building"


def activate(index_dir, n):
    """The building dir is complete: give it its final name, switch the pointer, store the number, prune. -> the number now active."""
    index_dir = Path(index_dir)
    vd = versions_dir(index_dir)
    with _lock(index_dir):
        building = vd / f"v{n}.building"
        if building.exists():
            os.rename(building, vd / f"v{n}")
        if not (vd / f"v{n}").is_dir():
            raise FileNotFoundError(f"index version {n} does not exist")
        if not index_dir.is_symlink() and index_dir.exists():
            raise RuntimeError("data/index is still a plain directory: ensure_layout() must run first")
        _point(index_dir, n)
        _store(n)
        prune(index_dir)
    return n


def prune(index_dir):
    """Keep the active version, the KEEP_OLD versions just below it, and any newer one (a rollback target going forward); delete the rest, and any abandoned
    "*.building" directory. -> the numbers deleted."""
    index_dir = Path(index_dir)
    vd = versions_dir(index_dir)
    active = active_number(index_dir)
    gone = []
    if active is None or not vd.is_dir():
        return gone
    below = [n for n in numbers(index_dir) if n < active]
    for n in below[:-KEEP_OLD] if KEEP_OLD else below:
        shutil.rmtree(vd / f"v{n}", ignore_errors=True)
        gone.append(n)
    for p in vd.glob("v*.building"):
        if not NAME.match(p.name):
            shutil.rmtree(p, ignore_errors=True)
    return gone


def rollback(index_dir):
    """Point at the version just below the active one. -> its number. Raises LookupError when there is none."""
    index_dir = Path(index_dir)
    with _lock(index_dir):
        active = active_number(index_dir)
        older = [n for n in numbers(index_dir) if active is not None and n < active]
        if not older:
            raise LookupError("There is no older index version to go back to.")
        n = older[-1]
        _point(index_dir, n)
        _store(n)
        return n
