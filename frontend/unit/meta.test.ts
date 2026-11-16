// Run: npm run test:unit
import test from "node:test";
import assert from "node:assert/strict";
import { askStatusOffered, parseMeta } from "../src/lib/meta.ts";

test("GET /api/meta with ask_status true means the progress endpoint is offered", () => {
  assert.equal(askStatusOffered({ ask_status: true, version: "1.0" }), true);
  assert.deepEqual(parseMeta({ ask_status: true, version: "1.0" }), { ask_status: true, version: "1.0" });
});

test("ask_status false, a missing field, a wrong type or no document all mean not offered", () => {
  assert.equal(askStatusOffered({ ask_status: false, version: "1.0" }), false);
  assert.equal(askStatusOffered({ version: "1.0" }), false);
  assert.equal(askStatusOffered({ ask_status: "yes" }), false);
  assert.equal(askStatusOffered(null), false);
  assert.equal(askStatusOffered("<html>"), false);
});

test("the old OpenAPI document no longer counts as an answer", () => {
  assert.equal(askStatusOffered({ paths: { "/api/ask/status/{request_id}": {} } }), false);
});

test("a missing version becomes an empty string, never undefined", () => {
  assert.equal(parseMeta({ ask_status: true })?.version, "");
});
