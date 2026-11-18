/** Polling for a background job: POST answered 202 {"job_id"}, then GET .../jobs/{job_id} until it is done. Pure (no fetch, no timers of its own), so it is unit-tested. */
export interface JobStatus<T> { done: boolean; step?: string; result?: T | null; error?: { status: number; message: string } | null }

export class JobFailed extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "JobFailed";
    this.status = status;
  }
}

export interface PollOptions { intervalMs?: number; maxMs?: number; sleep?: (ms: number) => Promise<void>; now?: () => number; onStep?: (step: string) => void }

/** Calls `fetchStatus` until the job is done; resolves with its result, rejects with JobFailed carrying the server's own message. */
export async function waitForJob<T>(fetchStatus: () => Promise<JobStatus<T>>, opts: PollOptions = {}): Promise<T> {
  const interval = opts.intervalMs ?? 1500;
  const maxMs = opts.maxMs ?? 15 * 60 * 1000;
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const now = opts.now ?? Date.now;
  const t0 = now();
  let last = "";
  for (;;) {
    const st = await fetchStatus();
    if (st.step && st.step !== last) { last = st.step; opts.onStep?.(st.step); }
    if (st.done) {
      if (st.error) throw new JobFailed(st.error.message, st.error.status);
      if (st.result == null) throw new JobFailed("The job ended without a result.", 500);
      return st.result;
    }
    if (now() - t0 > maxMs) throw new JobFailed("This is taking longer than expected. Check the notes list before trying again.", 504);
    await sleep(interval);
  }
}
