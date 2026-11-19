"""Step 6B item 4: nothing exam-secure, unpublished or archived can reach a student. Read-only audit of the code paths, locked in with tests.

What the code does (see docs/DEPLOY.md, "Exam-secure check"):
  * the question bank is never indexed: search, /ask, citations and the Guide cannot return a bank question. A quiz takes bank questions only from
    integrate.bank_candidates (approved AND practice); an AI question whose bank row is exam-secure / retired / instructor-made is never reused (ai_item_ok);
  * exam-secure texts are used only for a local similarity check: they are never put into a model prompt; the style examples are approved practice questions only;
  * a note or guide reaches the index only when it is PUBLISHED (the staged copy is built next to the live one and swapped in); archive takes it out again
    (sections, chunks, guide map). The Guide lists, stations and slide images come from the same published map;
  * a student's search scope is the intersection of what they picked and what they were granted (never wider); an unpublished document has no grant.
"""
import json
import random

import pytest

from app_api import catalog
from app_api.deps import Ctx
from app_api.errors import ApiError
from app_api.routers import ask as ask_router
from src.qbank import integrate
from src.quiz import service
from src.quiz.store import QuizStore
from tests.quiz_fakes import EMPTY_CTX, HAND, Behavior, install, runtime
from tests.test_question_bank import make_bank_for_quiz
from tests.test_notes_manager import NM, lab, pptx_bytes  # noqa: F401  (lab is a fixture)

SECRETS = ("DRAFTSECRET", "SECURESECRET", "RETIREDSECRET", "IMPORTSECRET")


def test_no_model_ever_sees_an_exam_secure_draft_retired_or_imported_question(monkeypatch):
    beh = Behavior()
    install(monkeypatch, beh)
    bank, ids = make_bank_for_quiz()
    st = QuizStore()
    out = service.new_quiz("s1", [HAND], {"mode": "materials", "n": 5, "selected": [HAND]}, runtime(), store=st, ctx=EMPTY_CTX, rng=random.Random(2), web_lookup=None,
                           ver_model="openai/gpt-oss-120b")
    assert out["status"] in ("ready", "partial", "offer") and beh.prompts, "the quiz really called the (fake) models"
    blob = "\n".join(beh.prompts)
    assert not any(w in blob for w in SECRETS)
    assert integrate.secure_texts(bank), "the exam-secure text exists and is used only locally"
    style = integrate.style_examples({"mode": "materials", "selected": [HAND]}, [HAND], bank)
    assert not any(w in " ".join(style) for w in SECRETS)


def test_what_the_student_is_sent_never_carries_the_secrets(monkeypatch):
    install(monkeypatch, Behavior())
    bank, ids = make_bank_for_quiz()
    st = QuizStore()
    out = service.new_quiz("s1", [HAND], {"mode": "materials", "n": 5, "selected": [HAND]}, runtime(), store=st, ctx=EMPTY_CTX, rng=random.Random(3), web_lookup=None,
                           ver_model="openai/gpt-oss-120b")
    opened = json.dumps(service.open_view("s1", out["quiz_id"], [HAND], store=st))
    sub = service.submit("s1", out["quiz_id"], [HAND], store=st)
    results = json.dumps(service.results("s1", sub["quiz_id"], [HAND], store=st))
    history = json.dumps(st.history("s1")) if hasattr(st, "history") else ""
    for blob in (opened, results, history):
        assert not any(w in blob for w in SECRETS)


def test_a_bank_question_that_becomes_exam_secure_or_is_still_a_draft_is_not_a_quiz_candidate():
    bank, ids = make_bank_for_quiz()
    served = {q["data"]["lead_in"] for q in bank.all() if integrate.servable(q)}
    assert all(not any(w in s for w in SECRETS) for s in served) and len(served) == 1
    for key in ("draft", "secure", "retired", "imported"):
        assert not integrate.servable(bank.get(ids[key]))
    cands = integrate.bank_candidates({"mode": "materials", "selected": [HAND], "n": 5}, [HAND], bank)
    assert [c["bank_id"] for c in cands] == [ids["served"]]


def test_a_student_cannot_widen_the_search_scope_with_lecture_ids(monkeypatch):
    monkeypatch.setattr(catalog, "lecture_title", lambda lid: {"L1": "Lecture 01", "L2": "Lecture 02"}.get(lid))
    ctx = Ctx.__new__(Ctx)
    monkeypatch.setattr(Ctx, "allowed", property(lambda self: ["Lecture 01"]))
    assert ask_router.scope_titles(ctx, None) == ["Lecture 01"]
    assert ask_router.scope_titles(ctx, ["L1"]) == ["Lecture 01"]
    assert ask_router.scope_titles(ctx, ["L2"]) == ["Lecture 01"]               # not granted: the choice is ignored, the grants stay
    assert ask_router.scope_titles(ctx, ["L1", "L2"]) == ["Lecture 01"]
    with pytest.raises(ApiError):
        ask_router.scope_titles(ctx, ["L9"])                                    # unknown lecture


def test_an_unpublished_or_archived_guide_is_not_in_the_guide_list_the_stations_or_the_chunks(lab, tmp_path, monkeypatch):
    from src import guide_images as GI
    monkeypatch.setattr(GI, "IMG_DIR", tmp_path / "guide_images")
    up = NM.create_upload("prof", "Class 78 - The Zebra Foot.pptx", pptx_bytes([("Hoof", "Cut through the zebra hoof capsule and expose the single enlarged third digit carefully."),
                                                                            ("Tendon", "Identify the long flexor tendon of the zebra digit and follow it to the bone.")]))
    doc = up["doc_id"]
    titles = lambda: [g["title"] for g in catalog.guides()]                       # noqa: E731
    chunks = lambda: [c for c in NM._read_jsonl(lab["gchunks"]) if "Zebra" in c.get("breadcrumb", "") or "Zebra" in c.get("source_file", "")]   # noqa: E731
    assert not any("Zebra" in t for t in titles()) and not chunks()               # prepared, not published: nothing is served
    NM.publish("prof", doc, access="all")
    assert any("Zebra" in t for t in titles()) and chunks()
    NM.archive("prof", doc)
    assert not any("Zebra" in t for t in titles()) and not chunks()               # archived: gone again, from the list and from the chunks that answers cite


def test_an_unpublished_note_is_not_found_by_search_and_gets_no_grant(lab):
    from tests.test_notes_manager import ZEBRA, ZQ, docx_bytes, search_titles
    from src import auth
    up = NM.create_upload("prof", "Lecture 41 - Zebra Gait - Notes.docx", docx_bytes(ZEBRA))
    assert up["doc_id"] not in search_titles(ZQ)
    assert all("Zebra" not in "".join(u.get("allowed_lectures", [])) for u in auth.load_users().values())
