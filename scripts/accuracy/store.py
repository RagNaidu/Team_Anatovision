"""Paths and the append-only JSONL helpers. Every result is appended the moment it exists, so a stop (a closed laptop, the cap) loses nothing."""
import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL = Path(os.environ.get("ACCURACY_DIR") or ROOT / "eval" / "accuracy")      # tests point this at a temp folder
_lock = threading.Lock()


def golden_dir():
    return EVAL / "golden"


def runs_dir():
    return EVAL / "runs"


def for_inglis():
    return EVAL / "for_inglis"


def for_teammates():
    return EVAL / "for_teammates"


def read_jsonl(path):
    p = Path(path)
    if not p.exists():
        return []
    out = []
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue          # a half-written last line after a hard stop: the item is simply run again
    return out


def append_jsonl(path, row):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(row, ensure_ascii=False) + "\n"
    with _lock:
        with p.open("a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())


def write_jsonl(path, rows):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    tmp.replace(p)


def done_keys(path, key):
    """The set of key(row) of rows already in a results file (resume)."""
    return {key(r) for r in read_jsonl(path)}
