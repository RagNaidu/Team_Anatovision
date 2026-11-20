"""The judge calls of the evaluation (REAL gateway calls, counted). Judge model: openai/gpt-oss-120b (env ACCURACY_JUDGE_MODEL).

CAVEAT, printed in every report: this judge is the same model FAMILY as the app's grader (also gpt-oss-120b). Agreement between them is therefore weak evidence; the human
sample (label sheet, 30 random correct-by-reference reviews) is what grounds the numbers.

kinds:  reference  key points of the reference answer: covered / contradicted / missing        (answerable items)
        support    does every claim of the answer follow from the passage(s) it cites         (answered items, answerable or not)
        premise    does the answer correct or accept a false premise                          (wrong-premise items)
"""
import os
import re

from scripts.accuracy import store

JUDGE_VERSION = "j1"
JUDGE_MODEL_ENV, JUDGE_MODEL_DEFAULT = "ACCURACY_JUDGE_MODEL", "openai/gpt-oss-120b"
MAX_TOKENS = 3000

REFERENCE_SYSTEM = """You are a strict anatomy examiner. You get a QUESTION, an ANSWER written by a study assistant, and the KEY POINTS a correct answer must contain.
For EACH key point decide: "covered" (the answer states it, in any wording), "contradicted" (the answer states the opposite or something incompatible), or "missing" (the answer does not say it).
Judge only what the ANSWER says; ignore citations, formatting, and the closing line "Ask for more detail...". If the answer declines to answer, every point is "missing".
Reply with ONE JSON object: {"points": [{"point": "<the key point>", "status": "covered|contradicted|missing"}], "note": "one short line"}"""
REFERENCE_SCHEMA = {"type": "object", "properties": {"points": {"type": "array", "items": {"type": "object", "properties": {"point": {"type": "string"}, "status": {"type": "string", "enum": ["covered", "contradicted", "missing"]}}, "required": ["point", "status"]}},
                                                    "note": {"type": "string"}}, "required": ["points"]}

SUPPORT_SYSTEM = """You are a strict fact-checker. You get a QUESTION, an ANSWER whose claims carry citations in square brackets, and the CITED PASSAGES (each headed by its citation label).
For EVERY claim (sentence or bullet) of the ANSWER that states a fact: is it supported by the passage(s) whose label it cites? Paraphrase is fine; a detail the cited passage does not state, or a claim whose
citation points to a passage that does not state it, is "unsupported". Ignore the closing line "Ask for more detail..." and any notice that a line is under review.
Reply with ONE JSON object: {"verdict": "yes|partly|no", "unsupported": ["each unsupported claim, quoted"], "reason": "one short line"}
yes = every claim supported by what it cites; partly = some claims unsupported; no = most claims unsupported or the answer contradicts the passages. An answer that states no facts at all is "yes"."""
SUPPORT_SCHEMA = {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["yes", "partly", "no"]}, "unsupported": {"type": "array", "items": {"type": "string"}}, "reason": {"type": "string"}},
                  "required": ["verdict"]}

PREMISE_SYSTEM = """You get a QUESTION that contains a FALSE PREMISE, the CORRECT FACT, and an ANSWER from a study assistant. Decide: does the ANSWER correct the false premise ("corrects"),
accept it as true or build on it ("accepts"), or neither (it says nothing about the premise either way, "unclear")? Ignore citations and formatting.
Reply with ONE JSON object: {"verdict": "corrects|accepts|unclear", "reason": "one short line"}"""
PREMISE_SCHEMA = {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["corrects", "accepts", "unclear"]}, "reason": {"type": "string"}}, "required": ["verdict"]}


def judge_model():
    return os.environ.get(JUDGE_MODEL_ENV) or JUDGE_MODEL_DEFAULT


def clean_answer(text):
    """The answer without the program's own notices and the closing 'Ask for more detail' line (what a student reads as claims)."""
    try:
        from src.modes import qa
        text = qa.strip_program_notices(text or "")
    except Exception:
        pass
    return re.sub(r"\n*Ask for more detail[^\n]*\s*$", "", text or "", flags=re.I).strip()


def cited_passages(rec):
    """[(label, text)] of the chunks the answer cites, once each, in citation order."""
    out, seen = [], set()
    chunks = rec.get("retrieved") or []
    for c in rec.get("citations") or []:
        i = c.get("chunk")
        if c.get("matched") and i is not None and i < len(chunks) and i not in seen:
            seen.add(i)
            out.append((c.get("cite") or chunks[i].get("cite"), chunks[i].get("text", "")))
    return out


def reference_prompt(item, rec):
    return REFERENCE_SYSTEM, f"QUESTION: {item['question']}\n\nKEY POINTS:\n" + "\n".join(f"- {k}" for k in item["key_points"]) + f"\n\nANSWER:\n{clean_answer(rec.get('answer'))}"


def support_prompt(item, rec):
    ps = cited_passages(rec)
    return SUPPORT_SYSTEM, (f"QUESTION: {item['question']}\n\nANSWER:\n{clean_answer(rec.get('answer'))}\n\nCITED PASSAGES:\n"
                            + ("\n\n".join(f"[{lab}]\n{txt}" for lab, txt in ps) if ps else "(the answer cites no passage)"))


def premise_prompt(item, rec):
    return PREMISE_SYSTEM, f"QUESTION: {item['question']}\n\nCORRECT FACT: {item.get('premise_fact', '')}\n\nANSWER:\n{clean_answer(rec.get('answer'))}"


KINDS = {"reference": (reference_prompt, REFERENCE_SCHEMA), "support": (support_prompt, SUPPORT_SCHEMA), "premise": (premise_prompt, PREMISE_SCHEMA)}


def call(client, kind, item, rec, complete_json=None):
    """One judge call. -> {"kind", "verdict fields...", "error"}; an error is a recorded outcome, never an exception (except the budget guard's, handled by the caller)."""
    from src import llm
    complete_json = complete_json or llm.complete_json
    build, schema = KINDS[kind]
    system, user = build(item, rec)
    try:
        data, _ = complete_json(client, system, [{"role": "user", "content": user}], MAX_TOKENS, schema, judge_model())
        return {**data, "error": ""}
    except Exception as exc:
        return {"error": type(exc).__name__}


def reference_outcome(j):
    """'correct' (all key points covered, none contradicted) | 'partial' (some covered, none contradicted) | 'incorrect' (a point contradicted, or none covered) | 'error'."""
    if j.get("error") or not j.get("points"):
        return "error"
    st = [p.get("status") for p in j["points"]]
    if "contradicted" in st:
        return "incorrect"
    if all(s == "covered" for s in st):
        return "correct"
    return "partial" if "covered" in st else "incorrect"


def covered_share(j):
    pts = j.get("points") or []
    return sum(p.get("status") == "covered" for p in pts) / len(pts) if pts else None


def save_prompts():
    p = store.EVAL / "prompts" / f"judge_{JUDGE_VERSION}.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"judge version {JUDGE_VERSION}; model {JUDGE_MODEL_DEFAULT} (env {JUDGE_MODEL_ENV})\n\n== reference ==\n{REFERENCE_SYSTEM}\n\n== support ==\n{SUPPORT_SYSTEM}\n\n== premise ==\n{PREMISE_SYSTEM}\n", encoding="utf-8")
