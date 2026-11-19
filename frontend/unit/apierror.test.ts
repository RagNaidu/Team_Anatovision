// Run: npm run test:unit
import test from "node:test";
import assert from "node:assert/strict";
import { ApiError, classify, describe, parseRetryAfter, timeoutFor, withBusyRetryOnce, NETWORK_MESSAGE, TIMEOUT_MESSAGE, networkError, timeoutError } from "../src/lib/apiError.ts";

const noSleep = async () => {};

test("401 is a session error (but a wrong login or /auth/me is not)", () => {
  assert.equal(classify(401, { error: "Please sign in." }, {}, "/chats").kind, "session");
  assert.equal(classify(401, { error: "Wrong username or password." }, {}, "/auth/login").kind, "other");
  assert.equal(classify(401, {}, {}, "/auth/me").kind, "other");
});

test("403 password_change_required is its own state", () => {
  const e = classify(403, { error: "password_change_required", message: "Change it." }, {}, "/ask");
  assert.equal(e.kind, "password_change");
  assert.equal(e.code, "password_change_required");
  assert.equal(classify(403, { error: "You don't have access." }, {}, "/ask").kind, "other");
});

test("429 says how many seconds, from Retry-After (10 if missing); a sign-in lockout keeps the server's words", () => {
  assert.equal(classify(429, { error: "rate_limited", message: "x" }, { retryAfter: "7" }, "/ask").message, "You're asking quickly. Try again in 7 seconds.");
  assert.equal(classify(429, { error: "rate_limited", message: "x" }, {}, "/ask").message, "You're asking quickly. Try again in 10 seconds.");
  assert.equal(classify(429, { error: "rate_limited" }, { retryAfter: "1" }, "/ask").message, "You're asking quickly. Try again in 1 second.");
  assert.equal(classify(429, { error: "Too many attempts." }, { retryAfter: "60" }, "/auth/login").message, "Too many attempts.");
  assert.equal(classify(429, { error: "Too many." }, {}, "/auth/change-password").kind, "other");
});

test("503 busy and quota are told apart; daily_limit and publish_window keep the server's message", () => {
  const busy = classify(503, { error: "busy", message: "Lots of students ...", request_id: "r1" }, { retryAfter: "10" }, "/ask");
  assert.equal(busy.kind, "busy"); assert.equal(busy.message, "Lots of students are asking right now."); assert.equal(busy.retryAfter, 10); assert.equal(busy.requestId, "r1");
  assert.equal(classify(503, { error: "quota", message: "x" }, {}, "/ask").message, "The AI service limit was reached. Tell your instructor.");
  assert.equal(classify(503, { error: "daily_limit", message: "Quiz building is paused for today." }, {}, "/quiz/build").message, "Quiz building is paused for today.");
  const w = classify(409, { error: "publish_window", message: "Publishing is only allowed between 18:00 and 07:00." }, {}, "/admin/notes/x/publish");
  assert.equal(w.kind, "publish_window"); assert.match(w.message, /18:00/);
  assert.equal(classify(409, { error: "Nothing is ready." }, {}, "/admin/notes/x/publish").kind, "other");
});

test("the request id comes from the body, else from the X-Request-ID header", () => {
  assert.equal(classify(500, { error: "x", request_id: "body-id" }, { requestId: "header-id" }).requestId, "body-id");
  assert.equal(classify(500, { error: "x" }, { requestId: "header-id" }).requestId, "header-id");
  assert.equal(classify(500, null, {}).requestId, null);
});

test("network error and timeout have their own messages and kinds", () => {
  assert.equal(networkError().kind, "network"); assert.equal(networkError().message, NETWORK_MESSAGE);
  assert.equal(timeoutError().kind, "timeout"); assert.equal(timeoutError().message, TIMEOUT_MESSAGE);
  assert.notEqual(NETWORK_MESSAGE, TIMEOUT_MESSAGE);
});

test("timeouts: /ask 85 s, everything else 15 s, env overrides both", () => {
  assert.equal(timeoutFor("/ask", false), 85000);
  assert.equal(timeoutFor("/chats", false), 15000);
  assert.equal(timeoutFor("/quiz/build", false), 15000);
  assert.equal(timeoutFor("/ask", false, { VITE_ASK_TIMEOUT_MS: "120000" }), 120000);
  assert.equal(timeoutFor("/chats", false, { VITE_API_TIMEOUT_MS: "5000" }), 5000);
  assert.equal(timeoutFor("/chats", false, { VITE_API_TIMEOUT_MS: "nonsense" }), 15000);
  assert.equal(timeoutFor("/guides/g1/stations/2/explain", false), 85000);        // calls that wait for the model
  assert.equal(timeoutFor("/admin/notes", true), 85000);                           // an upload
});

test("Retry-After is whole seconds; a date or nonsense is ignored", () => {
  assert.equal(parseRetryAfter("10"), 10); assert.equal(parseRetryAfter("2.2"), 3); assert.equal(parseRetryAfter(null), null);
  assert.equal(parseRetryAfter("Wed, 21 Oct 2026 07:28:00 GMT"), null); assert.equal(parseRetryAfter(""), null); assert.equal(parseRetryAfter("-3"), null);
});

test("503 busy is retried ONCE after Retry-After, and the second success is returned", async () => {
  let calls = 0; const waits: number[] = []; const slept: number[] = [];
  const out = await withBusyRetryOnce(async () => { calls++; if (calls === 1) throw new ApiError("busy", 503, { kind: "busy", retryAfter: 7 }); return "answer"; },
    { sleep: async (ms) => { slept.push(ms); }, onWait: (s) => waits.push(s) });
  assert.equal(out, "answer"); assert.equal(calls, 2); assert.deepEqual(waits, [7]); assert.deepEqual(slept, [7000]);
});

test("a second busy is thrown (the screen then shows Retry); it is never retried a second time", async () => {
  let calls = 0;
  await assert.rejects(withBusyRetryOnce(async () => { calls++; throw new ApiError("busy", 503, { kind: "busy" }); }, { sleep: noSleep }),
    (e: unknown) => e instanceof ApiError && e.kind === "busy");
  assert.equal(calls, 2);
});

test("only busy is retried; the wait is 10 s by default and at most 30 s", async () => {
  let calls = 0;
  await assert.rejects(withBusyRetryOnce(async () => { calls++; throw new ApiError("quota", 503, { kind: "quota" }); }, { sleep: noSleep }));
  assert.equal(calls, 1);
  const waits: number[] = [];
  await withBusyRetryOnce(async () => { if (waits.length === 0) throw new ApiError("b", 503, { kind: "busy" }); return 1; }, { sleep: noSleep, onWait: (s) => waits.push(s) });
  await withBusyRetryOnce(async () => { if (waits.length === 1) throw new ApiError("b", 503, { kind: "busy", retryAfter: 600 }); return 1; }, { sleep: noSleep, onWait: (s) => waits.push(s) });
  assert.deepEqual(waits, [10, 30]);
});

test("describe gives the message and the ref line, and a plain fallback for anything else", () => {
  const d = describe(new ApiError("Nope.", 500, { requestId: "abc123" }));
  assert.equal(d.message, "Nope."); assert.equal(d.ref, "abc123");
  assert.equal(describe(new Error("boom")).ref, null); assert.match(describe(new Error("boom")).message, /Something went wrong/);
});
