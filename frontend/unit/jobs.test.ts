// Run: npm run test:unit
import test from "node:test";
import assert from "node:assert/strict";
import { JobFailed, waitForJob, type JobStatus } from "../src/lib/jobs.ts";

const noSleep = async () => {};

test("it polls until the job is done and returns the result", async () => {
  const seq: JobStatus<{ n: number }>[] = [{ done: false, step: "Building the search index" }, { done: false, step: "Checking that the new text can be found" }, { done: true, step: "Done", result: { n: 7 } }];
  let i = 0;
  const steps: string[] = [];
  const out = await waitForJob(async () => seq[i++], { sleep: noSleep, onStep: (s) => steps.push(s) });
  assert.deepEqual(out, { n: 7 });
  assert.equal(i, 3);
  assert.deepEqual(steps, ["Building the search index", "Checking that the new text can be found", "Done"]);
});

test("a failed job rejects with the server's own message and status", async () => {
  await assert.rejects(waitForJob(async () => ({ done: true, error: { status: 409, message: "This version is not ready yet." } }), { sleep: noSleep }),
    (e: unknown) => e instanceof JobFailed && e.message === "This version is not ready yet." && e.status === 409);
});

test("a finished job with neither a result nor an error is an error, not an endless wait", async () => {
  await assert.rejects(waitForJob(async () => ({ done: true }), { sleep: noSleep }), JobFailed);
});

test("it gives up after maxMs", async () => {
  let t = 0;
  await assert.rejects(waitForJob(async () => ({ done: false }), { sleep: async () => { t += 1000; }, now: () => t, maxMs: 3500 }),
    (e: unknown) => e instanceof JobFailed && e.status === 504);
});

test("a thrown poll error (the network) is passed on, not swallowed", async () => {
  await assert.rejects(waitForJob(async () => { throw new Error("offline"); }, { sleep: noSleep }), /offline/);
});
