"""Turns the raw files of one run (requests_student.jsonl, requests_professor.jsonl, health.jsonl, resources.jsonl, fake_stats.json, integrity.json, the app log) into numbers
and pass/fail rows. Pure functions over files; unit-tested on small made-up inputs (tests/test_loadtest_analyze.py)."""
import json
import re
from collections import Counter
from pathlib import Path

HARD_DEADLINE_MS = 75_000


def read_jsonl(path):
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def pct(values, q):
    xs = sorted(values)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def asks(reqs):
    return [r for r in reqs if r["name"] == "ASK end-to-end"]


def ask_stats(reqs, t_from=0, t_to=1e12):
    a = [r for r in asks(reqs) if t_from <= r["t"] <= t_to]
    first = Counter((r.get("extra") or {}).get("first") for r in a)
    final = Counter((r.get("extra") or {}).get("final") for r in a)
    ok = [r for r in a if (r.get("extra") or {}).get("final") == "ok"]
    grades = Counter((r.get("extra") or {}).get("grade") or "none" for r in ok)
    kinds = Counter((r.get("extra") or {}).get("kind") or "none" for r in ok)
    ms = [r["ms"] for r in ok]
    n = len(a)
    return {"asks": n, "first_attempt": dict(first), "final": dict(final), "busy_first_pct": round(100 * first.get("busy", 0) / n, 2) if n else 0,
            "busy_final_pct": round(100 * final.get("busy", 0) / n, 2) if n else 0, "ok": len(ok), "grades": dict(grades), "kinds": dict(kinds), "error_answers": kinds.get("error", 0),
            "answers_without_grade": sum(1 for r in ok if (r.get("extra") or {}).get("kind") in ("answer", "term_lookup") and (r.get("extra") or {}).get("grade") not in ("checked", "not_supported", "unverified")),
            "e2e_ms": {"p50": pct(ms, .5), "p95": pct(ms, .95), "p99": pct(ms, .99), "max": max(ms) if ms else None},
            "over_hard_deadline": sum(1 for r in reqs if r["name"] == "POST /api/ask" and t_from <= r["t"] <= t_to and r["ms"] > HARD_DEADLINE_MS),   # one REQUEST: the server's 75 s cap is per request (an end-to-end time includes the client's automatic retry and its wait)
            "e2e_over_75s": sum(1 for r in a if r["ms"] > HARD_DEADLINE_MS),
            "server_errors": sum(v for k, v in final.items() if k and k.startswith("http_5")), "connection_or_timeout": final.get("http_0", 0)}


def endpoint_stats(reqs):
    by = {}
    for r in reqs:
        if r["name"] in ("ASK end-to-end",):
            continue
        by.setdefault(r["name"], []).append(r)
    out = {}
    for name, rs in by.items():
        ms = [r["ms"] for r in rs]
        out[name] = {"n": len(rs), "p50": pct(ms, .5), "p95": pct(ms, .95), "max": max(ms), "status": dict(Counter(r["status"] for r in rs))}
    return out


def five_xx(reqs):
    """5xx answers that are not a deliberate 503 busy / quota."""
    bad = [r for r in reqs if r["status"] >= 500 and not (r["status"] == 503 and r.get("error") in ("busy", "quota", "daily_limit"))]
    return {"count": len(bad), "by_name": dict(Counter((r["name"], r["status"], r.get("error")) .__repr__() for r in bad))}


def health_stats(rows):
    out = {}
    for path in ("/api/health", "/api/ready"):
        rs = [r for r in rows if r["path"] == path]
        ms = [r["ms"] for r in rs if r["status"] == 200]
        out[path] = {"n": len(rs), "non_200": sum(1 for r in rs if r["status"] != 200), "p50": pct(ms, .5), "p99": pct(ms, .99), "max": max(ms) if ms else None}
    return out


def resource_stats(rows, skip_s=300):
    """Growth after the first 5 minutes, judged on the MEDIANS of the first and the last third of the samples taken after that (one sample is noise: connections come and go).
    Memory is USS (the physical footprint) when the run recorded it, else RSS (unreliable on macOS: compressed pages drop out of it)."""
    after = [r for r in rows if r["t"] >= skip_s]
    if len(after) < 6:
        return {"samples": len(rows), "note": "run shorter than the 5-minute warm-up plus 6 samples"}
    key = "uss" if all(r.get("uss") for r in rows) else "rss"
    third = max(2, len(after) // 3)
    med = lambda xs: sorted(xs)[len(xs) // 2]
    first = {k: med([r[k] for r in after[:third]]) for k in (key, "fds", "threads")}
    last = {k: med([r[k] for r in after[-third:]]) for k in (key, "fds", "threads")}
    growth = round(100 * (last[key] - first[key]) / first[key], 1) if first[key] else 0
    return {"samples": len(rows), "memory_metric": key, "rss_growth_pct_after_5min": growth, "rss_mb_first": round(first[key] / 1e6), "rss_mb_last": round(last[key] / 1e6), "rss_mb_max": round(max(r[key] for r in rows) / 1e6),
            "fds_first": first["fds"], "fds_last": last["fds"], "fds_max": max(r["fds"] for r in rows), "threads_first": first["threads"], "threads_last": last["threads"], "threads_max": max(r["threads"] for r in rows),
            "fd_growth": last["fds"] - first["fds"], "thread_growth": last["threads"] - first["threads"]}


def log_counts(folder):
    n_locked = n_trace = 0
    for f in Path(folder).glob("app*.log"):
        text = f.read_text(errors="replace")
        n_locked += len(re.findall(r"database is locked", text, re.I))
        n_trace += text.count("Traceback (most recent call last)")
    return {"database_is_locked": n_locked, "tracebacks": n_trace}


def gateway_calls(fake, reqs, seconds):
    calls = fake.get("calls", {})
    n_ask_200 = sum(1 for r in reqs if r["name"] == "POST /api/ask" and r["status"] == 200)
    total = sum(calls.values())
    per = {k: round(v / n_ask_200, 2) for k, v in calls.items()} if n_ask_200 else {}
    per_ask = round(total / n_ask_200, 2) if n_ask_200 else None
    hold = max(seconds, 1)
    return {"fake_calls": calls, "asks_answered_200": n_ask_200, "calls_per_ask": per_ask, "per_kind_per_ask": per, "asks_per_hour_observed": round(n_ask_200 / hold * 3600),
            "calls_per_hour_observed": round(total / hold * 3600), "fake_peak_inflight": fake.get("peak_inflight"), "fake_peak_per_key": fake.get("peak_inflight_per_key"),
            "fake_cap_hits": fake.get("cap_hits"), "fake_status": fake.get("status"), "grader_outcomes": fake.get("grader_outcomes")}


def windows(reqs, size=30, t_from=0, t_to=1e12):
    """Per 30-second window: asks, ok, p95 end-to-end, busy, errors (for recovery and failure-injection timelines)."""
    out = {}
    for r in asks(reqs):
        if t_from <= r["t"] <= t_to:
            out.setdefault(int(r["t"] // size) * size, []).append(r)
    rows = []
    for w in sorted(out):
        rs = out[w]
        ex = [(x.get("extra") or {}) for x in rs]
        ms = [x["ms"] for x in rs if (x.get("extra") or {}).get("final") == "ok"]
        rows.append({"t": w, "asks": len(rs), "ok": len(ms), "p95_ms": pct(ms, .95), "busy": sum(1 for e in ex if e.get("final") == "busy"), "errors": sum(1 for e in ex if (e.get("final") or "").startswith("http_") or e.get("kind") == "error"),
                     "unverified": sum(1 for e in ex if e.get("grade") == "unverified"), "not_supported": sum(1 for e in ex if e.get("grade") == "not_supported")})
    return rows


def summarize(folder, scenario, timeline=()):
    f = Path(folder)
    reqs = read_jsonl(f / "requests_student.jsonl") + [dict(r, role="prof") for r in read_jsonl(f / "requests_professor.jsonl")]
    stud = [r for r in reqs if r.get("role") != "prof"]
    health = read_jsonl(f / "health.jsonl")
    res = read_jsonl(f / "resources.jsonl")
    fake = json.loads((f / "fake_stats.json").read_text()) if (f / "fake_stats.json").exists() else {}
    integrity = json.loads((f / "integrity.json").read_text()) if (f / "integrity.json").exists() else {}
    duration = max((r["t"] for r in reqs), default=0)
    a = ask_stats(stud)
    ep = endpoint_stats(reqs)
    non_ask = {k: v for k, v in ep.items() if k not in ("POST /api/ask", "POST /api/quiz/build", "GET /api/quiz/jobs/[id]")}
    worst = max(((v["p95"] or 0, k) for k, v in non_ask.items()), default=(0, ""))
    out = {"scenario": scenario, "duration_s": round(duration), "asks": a, "endpoints": ep, "non_ask_worst_p95_ms": {"ms": round(worst[0], 1), "endpoint": worst[1]}, "five_xx_unexpected": five_xx(reqs), "health": health_stats(health),
           "resources": resource_stats(res), "logs": log_counts(f), "gateway": gateway_calls(fake, stud, duration), "integrity": integrity, "windows_30s": windows(stud),
           "events": json.loads((f / "events.json").read_text()) if (f / "events.json").exists() else []}
    h = out["health"]["/api/health"]
    out["headline"] = {"asks": a["asks"], "ok": a["ok"], "busy_first_pct": a["busy_first_pct"], "busy_final_pct": a["busy_final_pct"], "e2e_p95_ms": a["e2e_ms"]["p95"], "e2e_max_ms": a["e2e_ms"]["max"],
                       "over_75s": a["over_hard_deadline"], "unexpected_5xx": out["five_xx_unexpected"]["count"], "locked": out["logs"]["database_is_locked"], "health_p99_ms": h["p99"],
                       "non_ask_worst_p95": out["non_ask_worst_p95_ms"], "calls_per_ask": out["gateway"]["calls_per_ask"], "grades": a["grades"], "error_answers": a["error_answers"], "answers_without_grade": a["answers_without_grade"],
                       "rss_growth_pct": out["resources"].get("rss_growth_pct_after_5min"), "fd_growth": out["resources"].get("fd_growth"), "thread_growth": out["resources"].get("thread_growth")}
    return out
