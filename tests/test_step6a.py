"""Step 6A backend items: thumbs on answers (own messages only, upsert, counts for the professor) and "Report a mistake" with its comment and grade
shown in the review queue. Same fixtures as tests/test_api.py."""
from fastapi.testclient import TestClient

from src import appstate, feedback, verified
from src.modes import qa
from tests.test_api import ask, client, login, new_chat, prof, stud, world  # noqa: F401  (fixtures)


def answer(stud_client, question="median nerve?"):
    cid = new_chat(stud_client)
    return cid, ask(stud_client, question, cid).json()


def test_thumbs_are_saved_replaced_and_removed(stud):
    cid, m = answer(stud)
    url = f"/api/messages/{m['id']}/feedback"
    assert stud.post(url, json={"value": "up"}).json() == {"ok": True}
    assert stud.get(f"/api/chats/{cid}").json()["messages"][1]["feedback"] == "up"
    assert stud.post(url, json={"value": "down"}).status_code == 200                       # replaces: still ONE row
    with appstate.read() as con:
        rows = con.execute("SELECT value FROM message_feedback").fetchall()
    assert [r["value"] for r in rows] == ["down"]
    assert stud.get(f"/api/chats/{cid}").json()["messages"][1]["feedback"] == "down"
    assert stud.post(url, json={"value": "none"}).status_code == 200
    assert stud.get(f"/api/chats/{cid}").json()["messages"][1]["feedback"] is None
    assert stud.post(url, json={"value": "sideways"}).status_code == 422


def test_thumbs_only_on_your_own_answers_and_never_on_a_question(world, stud):
    cid, m = answer(stud)
    other = TestClient(world)
    login(other, "other")
    assert other.post(f"/api/messages/{m['id']}/feedback", json={"value": "up"}).status_code == 404
    assert stud.post(f"/api/messages/{cid}:0/feedback", json={"value": "up"}).status_code == 404          # message 0 is the question
    assert stud.post("/api/messages/garbage/feedback", json={"value": "up"}).status_code == 404
    with appstate.read() as con:
        assert con.execute("SELECT count(*) AS c FROM message_feedback").fetchone()["c"] == 0


def test_students_only_and_anonymous_are_refused(world, prof):
    assert prof.post("/api/messages/x:1/feedback", json={"value": "up"}).status_code in (401, 403)
    assert TestClient(world).post("/api/messages/x:1/feedback", json={"value": "up"}).status_code == 401


def test_one_thumb_per_student_per_message_in_the_table(stud):
    cid, m = answer(stud)
    feedback.set_value("stud", m["id"], "up")
    feedback.set_value("stud", m["id"], "up")
    feedback.set_value("someone", m["id"], "down")                       # another student may rate the same message id
    assert feedback.counts() == {"up": 1, "down": 1}
    assert feedback.values_for("stud", [m["id"], "x"]) == {m["id"]: "up"}


def test_the_professor_stats_show_thumb_counts(world, stud):
    cid, m = answer(stud)
    feedback.set_value("stud", m["id"], "up")
    feedback.set_value("other", m["id"], "down")
    c = TestClient(world)
    login(c, "prof")
    s = c.get("/api/admin/stats").json()
    assert s["feedback_7d"] == {"up": 1, "down": 1} and s["feedback_total"] == {"up": 1, "down": 1}


def test_a_report_keeps_its_comment_and_shows_it_with_the_grade_and_the_grader_verdict(world, stud):
    cid, m = answer(stud, "median nerve?")
    qa.append_flag({"type": "answer_check", "source": "qa", "question": "median nerve?", "answer": "a", "regenerated_answer": "", "cited_ids": ["n1"],
                    "grade": "not_supported", "reason": "fix", "grader": [{"overall": "fix", "claims": [{"text": "t", "supported": "no", "citation_correct": False}]}],
                    "grader_model": "m", "answer_model": "a", "prompt_version": "g1", "grader_mode": "label"}, key="answer_check|qa|r1")
    assert stud.post(f"/api/messages/{m['id']}/flag", json={"reason": "The answer is wrong", "comment": "The carpal tunnel part is off."}).json() == {"ok": True}
    [report] = [f for f in verified.read_flags() if f["type"] == "student_report"]
    assert report["comment"] == "The carpal tunnel part is off." and report["grade"] in ("checked", "not_supported", "unverified", "off")
    c = TestClient(world)
    login(c, "prof")
    items = c.get("/api/admin/review?type=student_report").json()["items"]
    [item] = items
    assert "The carpal tunnel part is off." in item["ai_note"] and "shown to the student as" in item["ai_note"]
    assert "Grader verdict on this question: fix" in item["ai_note"] and item["grader"]["grade"] == "not_supported"
    assert item["grader"]["grader"][0]["claims"][0]["supported"] == "no"


def test_a_report_without_a_matching_check_has_no_grader_part(world, stud):
    cid, m = answer(stud, "ulnar nerve?")
    stud.post(f"/api/messages/{m['id']}/flag", json={"reason": "The answer is wrong"})
    c = TestClient(world)
    login(c, "prof")
    [item] = c.get("/api/admin/review?type=student_report").json()["items"]
    assert item.get("grader") is None and "Grader verdict" not in item["ai_note"]
