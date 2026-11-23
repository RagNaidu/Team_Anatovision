import test from "node:test";
import assert from "node:assert/strict";
import { basisOf, gradeInfo } from "../src/lib/grade.ts";
import { nextThumb, thanksFor, thumbValue } from "../src/lib/feedback.ts";

test("each grade has its words and an icon (never colour only)", () => {
  assert.deepEqual(gradeInfo("checked"), { label: "Checked against course notes", icon: "check", warning: false });
  assert.deepEqual(gradeInfo("not_supported"), { label: "Couldn't fully confirm this from the notes. Check the cited pages.", icon: "warn", warning: true });
  assert.deepEqual(gradeInfo("unverified"), { label: "Not verified. Check the notes.", icon: "unknown", warning: true });
});

test("the words follow what the answer was built from: course notes only when the notes were a source", () => {
  assert.equal(gradeInfo("checked", "web")?.label, "Checked against the cited source");
  assert.equal(gradeInfo("checked", "reference")?.label, "Checked against the reference text");
  assert.equal(gradeInfo("checked", "notes")?.label, "Checked against course notes");
  for (const b of ["web", "reference"] as const) for (const g of ["not_supported", "unverified"] as const) assert.ok(!/notes/i.test(gradeInfo(g, b)!.label), `${g} ${b}`);
  assert.equal(gradeInfo("not_supported", "web")?.warning, true); assert.equal(gradeInfo("checked", "web")?.icon, "check");
  assert.equal(gradeInfo("off", "web"), null);
});

test("basisOf: notes, guide or a verified fix win, then web, then OpenStax only; no sources keeps the notes wording", () => {
  assert.equal(basisOf([{ type: "wikipedia" }]), "web"); assert.equal(basisOf([{ type: "web" }, { type: "openstax" }]), "web");
  assert.equal(basisOf([{ type: "openstax" }]), "reference"); assert.equal(basisOf([{ type: "openstax" }, { type: "notes" }]), "notes");
  assert.equal(basisOf([{ type: "guide" }]), "notes"); assert.equal(basisOf([{ type: "verified_fix" }, { type: "wikipedia" }]), "notes");
  assert.equal(basisOf([]), "notes"); assert.equal(basisOf(undefined), "notes");
});

test("grade off, missing or unknown shows no badge", () => {
  assert.equal(gradeInfo("off"), null); assert.equal(gradeInfo(undefined), null); assert.equal(gradeInfo(null), null); assert.equal(gradeInfo("excellent"), null);
});

test("a thumb is replaced, or taken back when pressed twice", () => {
  assert.equal(nextThumb(null, "up"), "up"); assert.equal(nextThumb("up", "down"), "down"); assert.equal(nextThumb("up", "up"), null);
});

test("the feedback call sends up, down or none", () => {
  assert.equal(thumbValue("up"), "up"); assert.equal(thumbValue("down"), "down"); assert.equal(thumbValue(null), "none");
  assert.equal(thanksFor("up"), "Thanks for the feedback."); assert.equal(thanksFor(null), "");
});
