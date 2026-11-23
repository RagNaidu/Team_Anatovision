import assert from "node:assert/strict";
import { test } from "node:test";
import { afterChange, passwordProblem } from "../src/lib/password.ts";

test("the forced screen asks only for the new password and its confirmation", () => {
  assert.equal(passwordProblem("short", "short"), "The new password needs at least 10 characters.");
  assert.equal(passwordProblem("123456789", "123456789"), "The new password needs at least 10 characters.");
  assert.equal(passwordProblem("student.one", "student.one", "STUDENT.ONE"), "The new password can't be your username.");
  assert.equal(passwordProblem("long-enough-pw", "long-enough-px"), "The two new passwords don't match.");
  assert.equal(passwordProblem("long-enough-pw", "long-enough-pw"), null);
  assert.equal(passwordProblem("ten-chars-1", "ten-chars-1"), null);
});

test("after the change: continue on success, back to sign-in on 401, stay on any other error", () => {
  assert.equal(afterChange(null), "continue");
  assert.equal(afterChange(401), "sign_in");
  assert.equal(afterChange(422), "stay");
  assert.equal(afterChange(429), "stay");
});
