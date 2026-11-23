"""The grade badge / note names what the answer was checked against: notes, the reference text (OpenStax only) or the cited web source."""
import pytest

from app_api import convert, schemas
from src import grader


def _view(types, grade="checked"):
    chunks = [{"source_type": t} for t in types]
    return {"answer_text": "An answer.", "sources_list": [{"n": i + 1, "chunk": i, "fix": None} for i in range(len(types))], "sources": chunks, "fixes": [],
            "grade": grade, "grade_note": grader.NOTES[grade], "footer": None, "notice": None, "status": "answered", "mode": "normal"}


@pytest.mark.parametrize("types,basis", [(["wikipedia"], "web"), (["web"], "web"), (["wikipedia", "openstax"], "web"), (["openstax"], "reference"), (["openstax", "notes"], "notes"),
                                         (["notes"], "notes"), (["guide"], "notes"), (["verified_fix", "wikipedia"], "notes"), ([], "notes")])
def test_basis_of_the_sources(types, basis):
    assert convert.grade_basis_of([{"type": t} for t in types]) == basis


def test_notes_wording_is_kept_for_the_notes_basis_and_dropped_for_the_others():
    for grade in ("checked", "not_supported", "unverified"):
        assert grader.note_for(grade, "notes") == grader.NOTES[grade]
        for basis in ("reference", "web"):
            n = grader.note_for(grade, basis)
            assert n and n != grader.NOTES[grade] and "the course notes" not in n
    assert grader.note_for("off", "web") == "" and grader.note_for("checked", "nonsense") == grader.NOTES["checked"]


def test_message_has_the_basis_and_its_note(monkeypatch):
    # sources_of / source_of need the real student view; build the pieces the same way the API does
    for types, basis in ((["wikipedia"], "web"), (["openstax"], "reference"), (["notes"], "notes")):
        monkeypatch.setattr(convert, "sources_of", lambda view, current=None, _t=types: [{"n": i + 1, "type": t} for i, t in enumerate(_t)])
        monkeypatch.setattr(convert, "markdown_of", lambda view, ns: "An answer.")
        m = convert.assistant_message(_view(types), id="c:1", created=0)
        assert m["grade_basis"] == basis and m["grade"] == "checked"
        assert m["grade_note"] == grader.note_for("checked", basis)
        assert schemas.Message.model_fields["grade_basis"] is not None


def test_ungraded_message_has_no_note(monkeypatch):
    monkeypatch.setattr(convert, "sources_of", lambda view, current=None: [{"n": 1, "type": "wikipedia"}])
    monkeypatch.setattr(convert, "markdown_of", lambda view, ns: "An answer.")
    m = convert.assistant_message(_view(["wikipedia"], "off"), id="c:1", created=0)
    assert m["grade"] == "off" and m["grade_note"] == "" and m["grade_basis"] == "web"
