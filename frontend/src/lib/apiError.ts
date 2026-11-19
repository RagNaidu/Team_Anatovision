// Pure error handling for the API client (no fetch, no timers of its own, no path aliases), so `npm run test:unit` can test it.
// The contract: docs/api_contract.md ("Capacity errors", "Accounts without single sign-on", "Notes manager").
import { messageFromBody } from "./apiBody.ts";

export type ErrorKind =
  | "session"           // 401: the session ended
  | "password_change"   // 403 password_change_required
  | "rate_limited"      // 429
  | "busy"              // 503 busy
  | "quota"             // 503 quota
  | "daily_limit"       // 503 daily_limit (quiz building paused)
  | "publish_window"    // 409 publish_window (instructor)
  | "timeout"           // the client gave up waiting
  | "network"           // the request never reached the server
  | "other";

export interface ErrorInfo { kind: ErrorKind; message: string; status: number; code: string | null; retryAfter: number | null; requestId: string | null }

export class ApiError extends Error {
  status: number;
  kind: ErrorKind;
  code: string | null;
  retryAfter: number | null;
  requestId: string | null;
  constructor(message: string, status: number, info: Partial<Omit<ErrorInfo, "message" | "status">> = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.kind = info.kind ?? "other";
    this.code = info.code ?? null;
    this.retryAfter = info.retryAfter ?? null;
    this.requestId = info.requestId ?? null;
  }
}

export const NETWORK_MESSAGE = "Can't reach the server. Check your connection and try again.";
export const TIMEOUT_MESSAGE = "The server took too long to answer. Try again in a moment.";
export const SESSION_MESSAGE = "Your session expired. Sign in again; what you typed is kept.";
export const PASSWORD_CHANGE_MESSAGE = "Choose a new password before you continue.";
export const BUSY_MESSAGE = "Lots of students are asking right now.";
export const QUOTA_MESSAGE = "The AI service limit was reached. Tell your instructor.";
export const BUSY_RETRY_DEFAULT_S = 10;
export const BUSY_RETRY_MAX_S = 30;

const CODES = new Set(["busy", "quota", "rate_limited", "daily_limit", "publish_window", "password_change_required"]);

export function rateLimitedMessage(seconds: number): string {
  return `You're asking quickly. Try again in ${seconds} second${seconds === 1 ? "" : "s"}.`;
}

/** Retry-After as whole seconds (the header carries seconds; an HTTP date or nonsense is ignored). */
export function parseRetryAfter(value: string | null | undefined): number | null {
  if (value == null || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? Math.min(Math.ceil(n), 3600) : null;
}

/** Turn a non-2xx response into the typed error. `path` matters for 429: a sign-in lockout keeps the server's own words. */
export function classify(status: number, body: unknown, headers: { retryAfter?: string | null; requestId?: string | null } = {}, path = ""): ApiError {
  const b = body && typeof body === "object" ? (body as Record<string, unknown>) : {};
  const code = typeof b.error === "string" && CODES.has(b.error) ? b.error : null;
  const serverMsg = messageFromBody(body);
  const requestId = (typeof b.request_id === "string" && b.request_id) || headers.requestId || null;
  const retryAfter = parseRetryAfter(headers.retryAfter);
  const mk = (kind: ErrorKind, message: string) => new ApiError(message, status, { kind, code, retryAfter, requestId });
  if (status === 401 && !path.startsWith("/auth/login") && !path.startsWith("/auth/me")) return mk("session", SESSION_MESSAGE);
  if (status === 403 && code === "password_change_required") return mk("password_change", PASSWORD_CHANGE_MESSAGE);
  if (status === 429 && !path.startsWith("/auth/")) return mk("rate_limited", rateLimitedMessage(retryAfter ?? BUSY_RETRY_DEFAULT_S));
  if (status === 503 && code === "busy") return mk("busy", BUSY_MESSAGE);
  if (status === 503 && code === "quota") return mk("quota", QUOTA_MESSAGE);
  if (status === 503 && code === "daily_limit") return mk("daily_limit", serverMsg || "Quiz building is paused for today.");
  if (status === 409 && code === "publish_window") return mk("publish_window", serverMsg || "Publishing is only allowed in the maintenance window.");
  return mk("other", serverMsg);
}

export function networkError(): ApiError { return new ApiError(NETWORK_MESSAGE, 0, { kind: "network" }); }
export function timeoutError(): ApiError { return new ApiError(TIMEOUT_MESSAGE, 0, { kind: "timeout" }); }

/** Which calls may wait for the model: /ask (the server's hard cap is 75 s, nginx allows 90 s) gets 85 s, everything else 15 s.
 *  env: VITE_ASK_TIMEOUT_MS and VITE_API_TIMEOUT_MS override them. Other calls that wait for a model (the Guide check and explain) and
 *  file uploads get the long limit too, so a slow answer is not mistaken for a dead server. */
export function timeoutFor(path: string, upload: boolean, env: { VITE_API_TIMEOUT_MS?: string; VITE_ASK_TIMEOUT_MS?: string } = {}): number {
  const num = (v: string | undefined, d: number) => { const n = Number(v); return v && Number.isFinite(n) && n > 0 ? n : d; };
  const long = path === "/ask" || /\/stations\/\d+\/(check|explain)$/.test(path) || upload;
  return long ? num(env.VITE_ASK_TIMEOUT_MS, 85000) : num(env.VITE_API_TIMEOUT_MS, 15000);
}

/** Run `call`; on a 503 busy wait Retry-After (default 10 s, at most 30 s) and try ONCE more. The second failure is thrown as it is (the screen then
 *  shows a Retry button). `onWait(seconds)` lets the screen say "Trying again in N seconds". */
export async function withBusyRetryOnce<T>(call: () => Promise<T>, opts: { sleep?: (ms: number) => Promise<void>; onWait?: (seconds: number) => void } = {}): Promise<T> {
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  try {
    return await call();
  } catch (e) {
    if (!(e instanceof ApiError) || e.kind !== "busy") throw e;
    const s = Math.min(e.retryAfter ?? BUSY_RETRY_DEFAULT_S, BUSY_RETRY_MAX_S);
    opts.onWait?.(s);
    await sleep(s * 1000);
    return call();
  }
}

/** The text of an error for a person, plus a small "ref: ..." line (the request id) to quote to support. */
export function describe(e: unknown, fallback = "Something went wrong. Please try again."): { message: string; ref: string | null; kind: ErrorKind; retryAfter: number | null } {
  if (e instanceof ApiError) return { message: e.message || fallback, ref: e.requestId, kind: e.kind, retryAfter: e.retryAfter };
  return { message: fallback, ref: null, kind: "other", retryAfter: null };
}
