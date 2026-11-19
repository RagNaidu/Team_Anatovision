import test from "node:test";
import assert from "node:assert/strict";
import { titleFor } from "../src/lib/pageTitle.ts";

test("every screen has its own title, the app name last", () => {
  assert.equal(titleFor("/login"), "Sign in - AnatoVision");
  assert.equal(titleFor("/ask"), "Ask - AnatoVision"); assert.equal(titleFor("/ask/c1"), "Ask - AnatoVision");
  assert.equal(titleFor("/admin/access/import"), "Import students - AnatoVision");
  assert.equal(titleFor("/admin/notes/doc1"), "Notes - AnatoVision");
  assert.equal(titleFor("/privacy/"), "Privacy - AnatoVision");
  assert.equal(titleFor("/nothing/here"), "AnatoVision");
});
test("the forced password screen has its own title", () => assert.equal(titleFor("/ask", true), "Choose a new password - AnatoVision"));
