"""The call budget of the evaluation: ONE persistent counter for every real gateway request of every subcommand, a hard cap, and per-item counts.

install(cap) wraps gateway.slot (every HTTP attempt to the gateway, including retries and the rerank request, goes through it), counts the attempt BEFORE it is
sent, and raises BudgetExhausted when the count would pass the cap, so the cap can never be exceeded. The counter lives in a SQLite file, so a restart or a
laptop sleep neither loses nor resets it. BudgetExhausted is an ordinary Exception on purpose: the pipeline turns it into a failed answer, and the runner
(see run.py) notices guard.exhausted and does NOT record that item, so it is run again after a resume.
"""
import contextlib
import sqlite3
import threading

DEFAULT_CAP = 2000          # the hard cap of Step 8
EXPECTED = 1300             # the budget the step expected to use


class BudgetExhausted(Exception):
    pass


class Guard:
    def __init__(self, path, cap=DEFAULT_CAP):
        self.path, self.cap = str(path), int(cap)
        self.lock = threading.Lock()
        self.exhausted = False
        self.per_user = {}
        self.by_label = {}                 # calls of this process by label (subcommand), for the report
        self.label = ""
        con = sqlite3.connect(self.path)
        con.execute("CREATE TABLE IF NOT EXISTS calls (label TEXT PRIMARY KEY, n INTEGER NOT NULL)")
        con.commit()
        con.close()

    def total(self):
        con = sqlite3.connect(self.path)
        try:
            return con.execute("SELECT COALESCE(SUM(n), 0) FROM calls").fetchone()[0]
        finally:
            con.close()

    def remaining(self):
        return max(0, self.cap - self.total())

    def take(self, user=""):
        """Count one request or raise BudgetExhausted. Atomic: the check and the increment are one step."""
        with self.lock:
            con = sqlite3.connect(self.path)
            try:
                tot = con.execute("SELECT COALESCE(SUM(n), 0) FROM calls").fetchone()[0]
                if tot >= self.cap:
                    self.exhausted = True
                    raise BudgetExhausted(f"call budget of {self.cap} reached")
                con.execute("INSERT INTO calls (label, n) VALUES (?, 1) ON CONFLICT(label) DO UPDATE SET n = n + 1", (self.label or "-",))
                con.commit()
            finally:
                con.close()
            self.per_user[user] = self.per_user.get(user, 0) + 1

    def calls_of(self, user):
        return self.per_user.get(user, 0)

    def by_label_totals(self):
        con = sqlite3.connect(self.path)
        try:
            return dict(con.execute("SELECT label, n FROM calls").fetchall())
        finally:
            con.close()


def install(guard, gateway_module=None):
    """Replace gateway.slot with a counting wrapper. Returns an undo function. Safe to call once per process."""
    from src import gateway
    gw = gateway_module or gateway
    original = gw.slot

    @contextlib.contextmanager
    def counted(kind=None, user=None):
        who = user if user is not None else gw._user.get()
        guard.take(who)
        with original(kind, user):
            yield

    gw.slot = counted

    def undo():
        gw.slot = original
    return undo
