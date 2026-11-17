"""A thread-safe memo for data that lives in files: it is recomputed only when one of the files changed (mtime and size), never on a timer.

    memo = mtimecache.Memo(loader)           # loader() -> the value
    value = memo.get(paths, extra=())        # paths: the files the value is made from; extra: anything else that changes it (an env setting)

The value is shared between threads: treat it as READ-ONLY. A missing file is part of the signature (its appearance is a change).
"""
import os
import threading
from pathlib import Path


def stat_of(path):
    try:
        st = os.stat(path)
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(path), None, None)


def signature(paths, extra=()):
    return tuple(stat_of(Path(p)) for p in paths) + tuple(extra)


class Memo:
    def __init__(self, loader):
        self.loader = loader
        self.lock = threading.Lock()
        self.sig, self.value, self.loads = None, None, 0

    def get(self, paths, extra=()):
        sig = signature(paths, extra)
        with self.lock:
            if self.sig != sig or self.loads == 0:
                self.value = self.loader()              # under the lock: a burst of requests after a change loads ONCE
                self.sig, self.loads = sig, self.loads + 1
            return self.value
