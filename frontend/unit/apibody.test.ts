// Run: npm run test:unit
import test from "node:test";
import assert from "node:assert/strict";
import { messageFromBody } from "../src/lib/apiBody.ts";

test("a coded error shows its message, not the code", () => {
  assert.equal(messageFromBody({ error: "busy", message: "Lots of students are asking right now. Trying again in a few seconds.", request_id: "x" }),
    "Lots of students are asking right now. Trying again in a few seconds.");
  assert.equal(messageFromBody({ error: "quota", message: "The AI service limit was reached. Tell your instructor." }), "The AI service limit was reached. Tell your instructor.");
});

test("an older error body keeps showing its error text", () => {
  assert.equal(messageFromBody({ error: "Please sign in." }), "Please sign in.");
});

test("nothing usable gives an empty string", () => {
  assert.equal(messageFromBody(null), "");
  assert.equal(messageFromBody("<html>"), "");
  assert.equal(messageFromBody({ error: 5 }), "");
});
