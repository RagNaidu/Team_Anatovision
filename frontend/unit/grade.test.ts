import test from "node:test";
import assert from "node:assert/strict";
import { gradeInfo } from "../src/lib/grade.ts";
import { nextThumb, thanksFor, thumbValue } from "../src/lib/feedback.ts";

test("each grade has its words and an icon (never colour only)", () => {
  assert.deepEqual(gradeInfo("checked"), { label: "Checked against course notes", icon: "check", warning: false });
  assert.deepEqual(gradeInfo("not_supported"), { label: "Couldn't fully confirm this from the notes. Check the cited pages.", icon: "warn", warning: true });
  assert.deepEqual(gradeInfo("unverified"), { label: "Not verified. Check the notes.", icon: "unknown", warning: true });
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
