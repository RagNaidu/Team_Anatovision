import test from "node:test";
import assert from "node:assert/strict";
import { problemCount, viewGrader } from "../src/lib/graderView.ts";
import { OVERRIDE_WARNING, tzShort, windowLabel } from "../src/lib/publishWindow.ts";

const claim = (text: string, supported: string, ok = true) => ({ text, supported, citation_correct: ok, cited_ids: ["S1"], evidence_id: ok ? "S1" : "" });
const g = { question: "q", grade: "not_supported", reason: "rewritten_not_fixed", grader_model: "gm", answer_model: "am", prompt_version: "g1", regenerated_answer: "again",
  grader: [{ overall: "fix", claims: [claim("A", "yes"), claim("B", "partial"), claim("C", "yes", false)], answers_question: true, out_of_scope_or_unsafe: false, feedback_for_regen: "Remove B.", error: "", model: "gm" },
           { overall: "pass", claims: [claim("A", "yes")], answers_question: true, out_of_scope_or_unsafe: false, feedback_for_regen: "", error: "", model: "gm" }] };

test("the grader JSON becomes readable rows", () => {
  const v = viewGrader(g)!;
  assert.equal(v.runs.length, 2); assert.equal(v.runs[0].overall, "fix"); assert.equal(v.runs[0].claims.length, 3);
  assert.deepEqual(v.runs[0].claims.map((c) => [c.supported, c.citationCorrect]), [["yes", true], ["partial", true], ["yes", false]]);
  assert.equal(problemCount(v.runs[0]), 2); assert.equal(problemCount(v.runs[1]), 0);
  assert.equal(v.runs[0].feedback, "Remove B."); assert.equal(v.rewritten, "again"); assert.equal(v.promptVersion, "g1");
});

test("odd or missing JSON never throws", () => {
  assert.equal(viewGrader(null), null); assert.equal(viewGrader({}), null);
  const v = viewGrader({ reason: "error", grader: [{ overall: "", claims: [{ text: 5, supported: "maybe" }], error: "timeout" }] })!;
  assert.equal(v.runs[0].claims[0].supported, "no"); assert.equal(v.runs[0].error, "timeout");
});

test("the publishing window sentence", () => {
  assert.equal(windowLabel({ window: "18:00-07:00", tz: "America/New_York", open: true }), "Publishing is allowed 18:00-07:00 ET.");
  assert.equal(windowLabel({ window: "12:00-13:00,18:00-07:00", tz: "America/New_York", open: false }), "Publishing is allowed 12:00-13:00, 18:00-07:00 ET. It is closed right now.");
  assert.equal(windowLabel(null), null); assert.equal(windowLabel({ window: "", tz: "x", open: true }), null);
  assert.equal(tzShort("America/New_York"), "ET");
});

test("the override warning is the one the professor was promised", () => {
  assert.equal(OVERRIDE_WARNING, "Students may briefly see unapproved text while the index is rebuilt. Only do this when no one is in the lab.");
});
