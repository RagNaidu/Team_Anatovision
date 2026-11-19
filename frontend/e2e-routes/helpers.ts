import type { Page, Route } from "@playwright/test";

export const SHOTS = "test-results/step6a/";

export const STUDENT = { id: "student1", name: "Student One", role: "student", must_change_password: false };
export const INSTRUCTOR = { id: "inglis", name: "Dr. Inglis", role: "instructor", must_change_password: false };
export const SCOPE = { lectures: [{ id: "L08", title: "Lecture 08 - The Femoral Triangle", granted: true }], guides: [] };

export function answer(over: Record<string, unknown> = {}) {
  return { id: "c1:1", role: "assistant", created_at: "2026-11-20T10:00:00Z", kind: "answer", markdown: "The median nerve passes through the carpal tunnel.", sources: [], footer: null,
    timing_ms: 1200, images: [], grade: "checked", grade_note: "", feedback: null, ...over };
}
export const userMsg = (n: number, text: string) => ({ id: `c1:${n}`, role: "user", created_at: "2026-11-20T10:00:00Z", kind: "answer", markdown: text, sources: [], footer: null, timing_ms: 0 });

export type Handler = (route: Route, body: unknown) => void | Promise<void>;
export const json = (route: Route, status: number, body: unknown, headers: Record<string, string> = {}) =>
  route.fulfill({ status, contentType: "application/json", headers: { "x-request-id": "req-test-1", ...headers }, body: JSON.stringify(body) });

/**
 * Answers every /api call from `routes` ("METHOD /path" -> status+body or a function). Calls that are not listed answer 404 and are recorded in `unmocked`.
 * Signed-in: the browser hint is set and GET /api/auth/me answers `me`.
 */
export async function mockApi(page: Page, routes: Record<string, Handler | unknown>, opts: { me?: unknown; signedIn?: boolean } = {}) {
  const calls: { key: string; body: unknown }[] = [];
  const unmocked: string[] = [];
  if (opts.signedIn !== false) await page.addInitScript(() => localStorage.setItem("av_signed_in", "true"));
  const table: Record<string, Handler | unknown> = {
    "GET /api/auth/me": { user: opts.me ?? STUDENT, preview: null },
    "GET /api/meta": { ask_status: true, version: "1.0", grader_mode: "label", publish_window: null, chat_retention_days: 90, question_log_retention_days: 90, web_fallback: false, voice_note: "" },
    "GET /api/scope": SCOPE,
    "GET /api/chats": [],
    "GET /api/ask/status/*": { stage: "searching" },
    ...routes,
  };
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const key = `${req.method()} ${decodeURIComponent(url.pathname)}`;
    let body: unknown = null;
    try { body = req.postDataJSON(); } catch { body = req.postData(); }
    const hit = table[key] ?? Object.entries(table).find(([k]) => k.endsWith("*") && key.startsWith(k.slice(0, -1)))?.[1];
    calls.push({ key, body });
    if (hit === undefined) { unmocked.push(key); return json(route, 404, { error: "not mocked" }); }
    if (typeof hit === "function") return (hit as Handler)(route, body);
    return json(route, 200, hit);
  });
  return { calls, unmocked, count: (key: string) => calls.filter((c) => c.key === key).length, last: (key: string) => [...calls].reverse().find((c) => c.key === key) };
}

export async function ask(page: Page, text: string) {
  await page.goto("/ask");
  const box = page.locator("#composer");
  await box.fill(text);
  await box.press("Enter");
}
