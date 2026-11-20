"""Pass/fail rows from the summaries of load-test runs.   .venv/bin/python -m scripts.loadtest.report [eval/loadtests/<run> ...]   (default: every run, newest of each name)

The criteria are the ones in docs/LOAD_TEST.md; each row prints the measured number next to the limit. Nothing here changes a number or a limit."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FD_NOISE, THREAD_NOISE = 5, 3          # sampling noise tolerated when judging "no growth" (documented in docs/LOAD_TEST.md)


def row(name, value, limit, ok):
    return {"check": name, "value": value, "limit": limit, "pass": bool(ok)}


def steady_rows(s, soak=False):
    a = s["asks"]
    r = s["resources"]
    rows = [row("unexpected 5xx (not 503 busy/quota)", s["five_xx_unexpected"]["count"], "0", s["five_xx_unexpected"]["count"] == 0),
            row("busy 503 on the first attempt, % of asks", a["busy_first_pct"], "< 2", a["busy_first_pct"] < 2),
            row("asks still busy after the one automatic retry, %", a["busy_final_pct"], "(info)", True),
            row("'database is locked' in the app log", s["logs"]["database_is_locked"], "0", s["logs"]["database_is_locked"] == 0),
            row("/api/health p99 ms", s["health"]["/api/health"]["p99"], "< 500", (s["health"]["/api/health"]["p99"] or 0) < 500),
            row("worst non-ask endpoint p95 ms", s["non_ask_worst_p95_ms"]["ms"], "< 1000", s["non_ask_worst_p95_ms"]["ms"] < 1000),
            row("ask end-to-end p95 ms", a["e2e_ms"]["p95"], "< 45000", (a["e2e_ms"]["p95"] or 0) < 45000),
            row("asks over the 75 s hard deadline", a["over_hard_deadline"], "0", a["over_hard_deadline"] == 0),
            row("answers without a grade (grade must be checked / not_supported / unverified)", a["answers_without_grade"], "0", a["answers_without_grade"] == 0),
            row("error answers ('could not answer just now')", a["error_answers"], "(info)", True)]
    if "fd_growth" in r:
        if r.get("memory_metric") == "uss":
            rows.append(row("memory growth after the first 5 min, % (physical footprint)", r["rss_growth_pct_after_5min"], "< 15", r["rss_growth_pct_after_5min"] < 15))
        else:
            rows.append(row("memory growth", "not judged: this run sampled RSS, which swings by hundreds of MB on macOS without a leak (see the soak run D)", "(info)", True))
        rows += [row("open file descriptors growth (median of the last third minus the first third)", r["fd_growth"], f"<= {FD_NOISE} (noise)", r["fd_growth"] <= FD_NOISE),
                 row("threads growth (same)", r["thread_growth"], f"<= {THREAD_NOISE} (noise)", r["thread_growth"] <= THREAD_NOISE)]
    rows.append(row("SQLite integrity_check on every database", "ok" if all(v == "ok" for k, v in s["integrity"].items() if k.endswith(".db")) else s["integrity"], "ok", all(v == "ok" for k, v in s["integrity"].items() if k.endswith(".db"))))
    return rows


def burst_rows(s):
    a = s["asks"]
    ok_ids = a["final"].get("ok", 0) + a["final"].get("busy", 0)
    rows = [row("asks made (3 bursts x 100 students)", a["asks"], "300", a["asks"] == 300),
            row("students who got an answer or a clean retryable busy", f"{ok_ids} of {a['asks']}", "all", ok_ids == a["asks"]),
            row("asks over 75 s", a["over_hard_deadline"], "0", a["over_hard_deadline"] == 0),
            row("busy 503 on the first attempt, %", a["busy_first_pct"], "< 10", a["busy_first_pct"] < 10),
            row("ask_progress rows not 'done' afterwards", s["integrity"].get("ask_progress_not_done"), "0", s["integrity"].get("ask_progress_not_done") == 0),
            row("unexpected 5xx", s["five_xx_unexpected"]["count"], "0", s["five_xx_unexpected"]["count"] == 0),
            row("ask end-to-end p95 ms", a["e2e_ms"]["p95"], "(info)", True)]
    return rows


def stress_rows(s):
    a = s["asks"]
    w = s["windows_30s"]
    drop = 540 if s["scenario"] == "C400" else 420
    after = [x for x in w if x["t"] >= drop]
    rec = next((x["t"] - drop for x in after if x["asks"] and x["busy"] == 0 and x["errors"] == 0 and (x["p95_ms"] or 0) <= 45000), None)
    return [row("unexpected 5xx (not 503 busy/quota)", s["five_xx_unexpected"]["count"], "0", s["five_xx_unexpected"]["count"] == 0),
            row("connection errors / client timeouts (hangs, crash)", a["connection_or_timeout"], "0", a["connection_or_timeout"] == 0),
            row("asks over 75 s", a["over_hard_deadline"], "0", a["over_hard_deadline"] == 0),
            row("busy 503 on the first attempt, % (the degradation)", a["busy_first_pct"], "(info: must be clean 503 busy)", True),
            row("seconds after the load dropped until a clean 30 s window", rec, "<= 120", rec is not None and rec <= 120),
            row("/api/health p99 ms", s["health"]["/api/health"]["p99"], "< 500", (s["health"]["/api/health"]["p99"] or 0) < 500)]


def table(name, rows):
    out = [f"**{name}**", "", "| Check | Measured | Limit | Result |", "|---|---|---|---|"]
    out += [f"| {r['check']} | {r['value']} | {r['limit']} | {'PASS' if r['pass'] else 'FAIL'} |" for r in rows]
    return "\n".join(out)


def rows_for(s):
    sc = s["scenario"]
    return burst_rows(s) if sc == "B" else stress_rows(s) if sc.startswith("C") else steady_rows(s, soak=sc == "D")


def main(argv):
    root = ROOT / "eval" / "loadtests"
    runs = [Path(a) for a in argv] or sorted(root.glob("*/summary.json"))
    for p in runs:
        p = p if p.name == "summary.json" else p / "summary.json"
        s = json.loads(p.read_text())
        print(table(p.parent.name, rows_for(s)), "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
