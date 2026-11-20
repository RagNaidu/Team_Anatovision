"""The synthetic part of the golden set: a student-style question and a short reference answer written by gpt-oss-120b from ONE indexed passage.

Passages are chosen, deterministically, across every lecture and across chunk types (lists, prose, short, long, dissection-guide steps), not only easy definitions.
Local filters throw away questions that copy the passage, are only a heading, name "the passage", or whose key points the passage does not state.
Synthetic reference answers are NOT ground truth until Dr. Inglis reviews them (eval/accuracy/for_inglis/review_synthetic.csv).
"""
import hashlib
import random
import re

from scripts.accuracy import store

SEED = 650
GEN_MODEL_ENV = "ACCURACY_GEN_MODEL"
GEN_MODEL_DEFAULT = "openai/gpt-oss-120b"
N_NOTES, N_GUIDE = 100, 20                 # target synthetic items (120)
OVERSHOOT = 1.4                            # candidates selected per target item (some are skipped or filtered)
MAX_TOKENS = 3000
VERBATIM_RUN = 6                           # a run of this many consecutive words copied from the passage = a verbatim question
LEXICAL_SHARE = 0.9                        # this share of the question's content words inside the passage = trivially lexical
GEN_VERSION = "syn1"

TYPES = ("identify", "list", "relationship", "function_or_why", "compare_or_clinical_link")
TYPE_HINT = {
    "identify": "ask the student to identify or define a specific structure, feature or term",
    "list": "ask for a set of items the passage lists (contents, boundaries, branches, parts)",
    "relationship": "ask about a relationship: what supplies it, what it passes through, what lies deep or superficial to it, where it attaches",
    "function_or_why": "ask what something does, or why it is arranged as it is, as far as the passage states it",
    "procedure": "ask how to carry out the step, where to cut or what to identify next, as a student in the dissection lab would",
    "compare_or_clinical_link": "ask a slightly harder question that asks the student to combine two facts of the passage (a comparison, or a consequence the passage itself states)",
}

PROMPT = """You write practice questions for a gross-anatomy course from ONE passage of the instructor's notes.

Write ONE question the way a first-year student would type it into a study assistant, and a reference answer made only from the passage.
Rules:
- The question must make sense with NO passage in front of the reader: name the structure or region; never write "the passage", "the notes", "this lecture", "above" or "according to".
- 8 to 30 words. Do not copy five or more words in a row from the passage into the question. Do not simply turn the heading into a question.
- Question style for this item: {hint}.
- The question must be answerable ONLY with facts the passage states.
- reference_answer: one to three sentences, ONLY facts the passage states. key_points: two to four short, separate facts a correct answer must contain, each stated by the passage.
- difficulty: easy (one fact), medium (a short list or a relationship), hard (several facts or a comparison).
- If the passage is only a heading, a figure label, or too thin for a good question, reply {{"skip": true, "reason": "..."}}.
Reply with ONE JSON object: {{"skip": false, "question": "...", "reference_answer": "...", "key_points": ["..."], "difficulty": "easy|medium|hard"}}"""

SCHEMA = {"type": "object", "properties": {"skip": {"type": "boolean"}, "reason": {"type": "string"}, "question": {"type": "string"}, "reference_answer": {"type": "string"},
                                          "key_points": {"type": "array", "items": {"type": "string"}}, "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]}},
          "required": ["skip"], "additionalProperties": True}

REGIONS = (("back_spine", ("Vertebral Column", "Muscles of the Back", "Nerves, Spinal Cord")),
           ("upper_limb", ("Shoulder", "Axilla", "Brachium", "Antebrachium", "The Hand")),
           ("lower_limb", ("Thigh", "Gluteal", "Leg", "Hip and Knee")),
           ("thorax", ("Heart", "Pleural Cavity")),
           ("abdomen_pelvis", ("Pelvic Cavity", "Perineum", "Posterior Abdominal Wall", "Digestive System", "Thoracoabdominal Wall")),
           ("head_neck", ("Cranial Fossa", "Skull", "Cranial Nerves", "Middle Ear", "Infratemporal", "Anterior Triangle", "Orbit", "Nose, Mouth")))
STOP = set("a an and are as at be been by can do does did for from has have how in into is it its of on or that the their there these this those to was were what when where "
           "which who why with within also than then such may most more other some each both via per not but if all any one two between about".split())


def region_of(lecture):
    for name, keys in REGIONS:
        if any(k.lower() in lecture.lower() for k in keys):
            return name
    return "other"


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def content_words(text):
    return [w for w in words(text) if w not in STOP and len(w) > 3]


def chunk_type(chunk):
    """What kind of passage it is: guide_step, list, prose, each short (< 350 characters), medium or long (> 900)."""
    t = chunk["text"]
    n = len(t)
    size = "short" if n < 350 else "long" if n > 900 else "medium"
    if chunk["source_type"] == "dissection_guide":
        return f"guide_step_{size}"
    bullets = sum(1 for ln in t.splitlines() if re.match(r"\s*([-*•]|\d+[.)])\s", ln))
    return f"{'list' if bullets >= 3 else 'prose'}_{size}"


def eligible(chunks):
    return [c for c in chunks if c["source_type"] in ("notes", "dissection_guide") and not c.get("superseded") and len(c["text"]) >= 200]


def select_candidates(chunks, n_notes=N_NOTES, n_guide=N_GUIDE, overshoot=OVERSHOOT, seed=SEED):
    """Deterministic, stratified: round-robin over lectures (in a seeded order); inside a lecture take chunks of different types before repeating a type.
    -> a list of chunks (notes first group, guides second), `overshoot` times the targets."""
    rng = random.Random(seed)
    out = []
    for stype, target in (("notes", n_notes), ("dissection_guide", n_guide)):
        pool = [c for c in eligible(chunks) if c["source_type"] == stype]
        by_lec = {}
        for c in sorted(pool, key=lambda c: hashlib.sha256(f"{seed}:{c['id']}".encode()).hexdigest()):
            by_lec.setdefault(c["lecture"], []).append(c)
        lecs = sorted(by_lec)
        rng.shuffle(lecs)
        want, picked, seen_types = int(round(target * overshoot)), [], {lec: set() for lec in lecs}
        while len(picked) < want and any(by_lec.values()):
            for lec in lecs:
                if len(picked) >= want:
                    break
                rest = by_lec[lec]
                if not rest:
                    continue
                fresh = [c for c in rest if chunk_type(c) not in seen_types[lec]]
                c = (fresh or rest)[0]
                rest.remove(c)
                seen_types[lec].add(chunk_type(c))
                picked.append(c)
        out.extend(picked)
    return out


def longest_shared_run(a_words, b_words):
    """Length of the longest run of consecutive words that appears in both lists."""
    best = 0
    index = {}
    for j, w in enumerate(b_words):
        index.setdefault(w, []).append(j)
    for i, w in enumerate(a_words):
        for j in index.get(w, ()):
            k = 0
            while i + k < len(a_words) and j + k < len(b_words) and a_words[i + k] == b_words[j + k]:
                k += 1
            best = max(best, k)
    return best


def check_generated(gen, chunk):
    """-> (ok, reason). The local filters of a generated item against its own passage."""
    if gen.get("skip"):
        return False, "skipped by the model"
    q, ref, kps = (gen.get("question") or "").strip(), (gen.get("reference_answer") or "").strip(), [k.strip() for k in gen.get("key_points") or [] if k.strip()]
    if not q or not ref or len(kps) < 2:
        return False, "missing question, reference or key points"
    n = len(q.split())
    if n < 6 or n > 40:
        return False, "question length"
    if re.search(r"\b(the passage|the notes|this lecture|the text above|according to)\b", q, re.I):
        return False, "refers to the passage"
    pw, qw = words(chunk["text"]), words(q)
    if longest_shared_run(qw, pw) >= VERBATIM_RUN:
        return False, "verbatim copy of the passage"
    qc = content_words(q)
    head = set(words(chunk["breadcrumb"]))
    if qc and all(w in head for w in qc):
        return False, "only the heading turned into a question"
    if qc and sum(w in set(pw) for w in qc) / len(qc) >= LEXICAL_SHARE and len(qc) >= 4:
        return False, "trivially lexical"
    pset = set(pw)
    for kp in kps:
        kc = content_words(kp)
        if kc and sum(w in pset for w in kc) / len(kc) < 0.6:
            return False, "a key point is not stated by the passage"
    return True, ""


def make_item(n, chunk, gen, qtype):
    return {"id": f"syn-{n:04d}", "source": "synthetic", "category": "answerable", "answerable": True, "question": gen["question"].strip(),
            "reference": gen["reference_answer"].strip(), "key_points": [k.strip() for k in gen["key_points"] if k.strip()],
            "lecture": chunk["lecture"], "region": region_of(chunk["lecture"]), "chunk_type": chunk_type(chunk), "difficulty": gen.get("difficulty", "medium"),
            "question_type": qtype, "source_chunk_id": chunk["id"], "section_id": chunk.get("section_id", ""), "breadcrumb": chunk["breadcrumb"],
            "source_type": chunk["source_type"], "gen_version": GEN_VERSION, "status": "SYNTHETIC, UNREVIEWED"}
