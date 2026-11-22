"""Log-privacy check for the container logs (Step 9-D): do the logs of a load-test run contain anything they must not?

Looks for, in the text of the container logs:
  - the TEXT of a question a student asked (every question the load test used, whole);
  - a long sentence of the course text (the answers are built from it: an answer or a passage in a log would show up as one of these);
  - a password (every temporary and every chosen password of the run) or the professor's password;
  - a session cookie value (the cookie token of every account that signed in) or the words Authorization / Bearer / Set-Cookie with a value;
  - the gateway key.
The result lists COUNTS per kind of thing and the log file, never the matching text itself, so the report cannot leak what it looks for.
"""
import json
import re
from pathlib import Path

SENTENCE_MIN = 60                 # characters: shorter pieces of course text are too common to mean anything


def sentences(texts):
    out = set()
    for t in texts:
        for s in re.split(r"(?<=[.!?])\s+", t or ""):
            s = s.strip()
            if len(s) >= SENTENCE_MIN:
                out.add(s)
    return sorted(out)


def scan(log_paths, questions=(), course_texts=(), passwords=(), tokens=(), keys=()):
    """-> {"files": {name: lines}, "findings": {kind: {file: count}}, "clean": bool}. Case-sensitive for secrets, case-insensitive for questions."""
    findings, files = {}, {}
    wanted = {"question text": [q for q in questions if len(q) >= 12], "course text (an answer or a passage)": sentences(course_texts),
              "password": [p for p in passwords if len(p) >= 8], "session cookie value": [t for t in tokens if len(t) >= 16], "gateway key": [k for k in keys if len(k) >= 8]}
    for path in map(Path, log_paths):
        if not path.exists():
            continue
        text = path.read_text(errors="replace")
        files[path.name] = text.count("\n")
        low = text.lower()
        for kind, needles in wanted.items():
            hay = low if kind == "question text" else text
            n = sum(1 for needle in needles if (needle.lower() if kind == "question text" else needle) in hay)
            if n:
                findings.setdefault(kind, {})[path.name] = n
        for label, rx in (("Authorization or Bearer header value", r"(?i)\b(authorization|bearer)\b[\s:=\"']+[A-Za-z0-9._~+/=-]{12,}"),
                          ("Set-Cookie or Cookie value", r"(?i)\b(set-cookie|cookie)\b[\s:=\"']+[A-Za-z0-9._~+/=-]{16,}"),
                          ("a password chosen by a load-test student (Lt-...)", r"Lt-[0-9a-f]{16}"),
                          ("a field called password with a value", r"(?i)[\"']?password[\"']?\s*[:=]\s*[\"']?[^\s\"',}{]{6,}")):
            n = len(re.findall(rx, text))
            if n:
                findings.setdefault(label, {})[path.name] = n
    return {"files": files, "findings": findings, "clean": not findings}


def main(argv):
    """python -m scripts.loadtest.log_privacy <run folder>   re-reads summary files only; the real check runs inside run_docker.py where the secrets are known."""
    print(json.dumps(json.loads((Path(argv[0]) / "log_privacy.json").read_text()), indent=1))


if __name__ == "__main__":
    import sys
    main(sys.argv[1:])
