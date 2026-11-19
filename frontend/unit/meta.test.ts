// Run: npm run test:unit
import test from "node:test";
import assert from "node:assert/strict";
import { askStatusOffered, parseMeta } from "../src/lib/meta.ts";

test("GET /api/meta with ask_status true means the progress endpoint is offered", () => {
  assert.equal(askStatusOffered({ ask_status: true, version: "1.0" }), true);
  assert.deepEqual(parseMeta({ ask_status: true, version: "1.0" }), { ask_status: true, version: "1.0", grader_mode: "off", publish_window: null,
    chat_retention_days: null, question_log_retention_days: null, web_fallback: false, voice_note: "" });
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

test("grader_mode is read from the meta document; an unknown or missing value means off", () => {
  assert.equal(parseMeta({ ask_status: true, grader_mode: "label" })?.grader_mode, "label");
  assert.equal(parseMeta({ ask_status: true, grader_mode: "block" })?.grader_mode, "block");
  assert.equal(parseMeta({ ask_status: true, grader_mode: "surprise" })?.grader_mode, "off");
  assert.equal(parseMeta({ ask_status: true })?.grader_mode, "off");
});

test("the publish window is read when the server has one, and is null otherwise", () => {
  assert.deepEqual(parseMeta({ ask_status: true, publish_window: { window: "18:00-07:00", tz: "America/New_York", open: false } })?.publish_window, { window: "18:00-07:00", tz: "America/New_York", open: false });
  assert.equal(parseMeta({ ask_status: true, publish_window: null })?.publish_window, null);
  assert.equal(parseMeta({ ask_status: true })?.publish_window, null);
});

test("the public settings are read; anything odd falls back to a safe default", () => {
  const m = parseMeta({ ask_status: true, chat_retention_days: 30, question_log_retention_days: 45, web_fallback: true, voice_note: "Browser speech." })!;
  assert.equal(m.chat_retention_days, 30); assert.equal(m.question_log_retention_days, 45); assert.equal(m.web_fallback, true); assert.equal(m.voice_note, "Browser speech.");
  const bad = parseMeta({ ask_status: true, chat_retention_days: "x", question_log_retention_days: -1, web_fallback: "yes", voice_note: 3 })!;
  assert.equal(bad.chat_retention_days, null); assert.equal(bad.question_log_retention_days, null); assert.equal(bad.web_fallback, false); assert.equal(bad.voice_note, "");
});
