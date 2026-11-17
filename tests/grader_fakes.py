"""A fake BullsAI gateway for the grader tests. OpenAI-shaped (client.chat.completions.create + with_options), no network.
Replies are scripted per kind: "answer" for the answering model, "grader" for the grading model (told apart by the model name).
A script item is a dict (sent as JSON), a str (sent as is) or an Exception (raised). The last item repeats once the list runs out."""
import json
from types import SimpleNamespace

GRADER_MODEL = "test/grader-1"
ANSWER_MODEL = "m"


def verdict(overall="pass", claims=None, **over):
    ok = [{"text": "The walls are six.", "cited_ids": ["S1"], "supported": "yes", "citation_correct": True, "evidence_id": "S1"}]
    d = {"claims": ok if claims is None else claims, "answers_question": True, "out_of_scope_or_unsafe": False, "guide_step_order_ok": None,
         "overall": overall, "feedback_for_regen": "" if overall == "pass" else "Remove the claim about the roof and cite S1."}
    d.update(over)
    return d


BAD_CLAIM = [{"text": "The roof is made of bone.", "cited_ids": ["S1"], "supported": "no", "citation_correct": False, "evidence_id": ""}]


class Gateway:
    def __init__(self, answers=(), grades=()):
        self.scripts = {"answer": list(answers), "grader": list(grades)}
        self.calls, self.options = [], []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def with_options(self, **kw):
        self.options.append(kw)
        return self

    def of(self, kind):
        return [c for c in self.calls if c["kind"] == kind]

    def create(self, **kw):
        kind = "grader" if kw["model"] == GRADER_MODEL else "answer"
        self.calls.append({"kind": kind, **kw})
        script = self.scripts[kind]
        if not script:
            raise AssertionError(f"no scripted {kind} reply left")
        item = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(item, Exception):
            raise item
        text = item if isinstance(item, str) else json.dumps(item)
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content=text))],
                               usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5), model=kw["model"])


class APITimeoutError(Exception):
    """Named like the openai exception so llm._plain_error classifies it as a timeout."""
