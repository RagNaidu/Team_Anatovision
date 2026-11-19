import test from "node:test";
import assert from "node:assert/strict";
import { afterChange, passwordProblem } from "../src/lib/password.ts";

test("the forced change screen checks the rules before it calls the server", () => {
  assert.equal(passwordProblem("", "long-enough-pw", "long-enough-pw"), "Enter your current password.");
  assert.equal(passwordProblem("temp", "short", "short"), "The new password needs at least 10 characters.");
  assert.equal(passwordProblem("0123456789", "0123456789", "0123456789"), "The new password must be different from the current one.");
  assert.equal(passwordProblem("temp", "student.one", "student.one", "STUDENT.ONE"), "The new password can't be your username.");
  assert.equal(passwordProblem("temp", "long-enough-pw", "long-enough-px"), "The two new passwords don't match.");
  assert.equal(passwordProblem("temp", "long-enough-pw", "long-enough-pw"), null);
  assert.equal(passwordProblem("temp", "ten-chars-1", "ten-chars-1"), null);
  assert.equal(passwordProblem("temp", "123456789", "123456789"), "The new password needs at least 10 characters.");
});

test("after the call: success continues, 401 goes back to sign-in politely, anything else stays", () => {
  assert.equal(afterChange(null), "continue"); assert.equal(afterChange(401), "sign_in"); assert.equal(afterChange(422), "stay"); assert.equal(afterChange(429), "stay");
});
