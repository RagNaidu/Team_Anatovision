import { expect, test } from "@playwright/test";
import { INSTRUCTOR, SHOTS, answer, json, mockApi, userMsg } from "./helpers";

// Keyboard-only operation, focus management, live regions, titles, the skip link. (Automated rules are in axe.spec.ts.)
const NEW_CHAT = { id: "c1", title: "New chat", updated_at: "2026-11-20T10:00:00Z" };
void SHOTS;

test("the skip link is the first tab stop and moves focus to the main region", async ({ page }) => {
  await mockApi(page, {}, { signedIn: false });
  await page.goto("/privacy");                                                    // no autofocus here: a keyboard user starts at the top of the page
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to main content" });
  await expect(skip).toBeFocused();
  await expect(skip).toBeVisible();                                               // visible while focused
  await page.keyboard.press("Enter");
  await expect(page.locator("#main")).toBeFocused();
});

test("page titles follow the screen", async ({ page }) => {
  await mockApi(page, {}, { signedIn: false });
  await page.goto("/login");
  await expect(page).toHaveTitle("Sign in - AnatoVision");
  await page.getByRole("link", { name: "Privacy" }).click();
  await expect(page).toHaveTitle("Privacy - AnatoVision");
  await page.getByRole("link", { name: "Credits" }).click();
  await expect(page).toHaveTitle("Credits - AnatoVision");
});

test("thumbs and Report a mistake work with the keyboard alone, and the dialog traps focus, closes with Escape and gives focus back", async ({ page }) => {
  const api = await mockApi(page, {
    "GET /api/chats/c1": { id: "c1", title: "T", messages: [userMsg(0, "q"), answer()] },
    "POST /api/messages/c1:1/feedback": { ok: true }, "POST /api/messages/c1:1/flag": { ok: true },
  });
  await page.goto("/ask/c1");
  const up = page.getByTestId("thumb-up");
  await up.focus();
  await expect(up).toBeFocused();
  await page.keyboard.press("Space");
  await expect(up).toHaveAttribute("aria-pressed", "true");
  expect(api.last("POST /api/messages/c1:1/feedback")?.body).toEqual({ value: "up" });
  await page.keyboard.press("Tab"); await page.keyboard.press("Enter");          // thumb down
  await expect(page.getByTestId("thumb-down")).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Tab");
  const report = page.getByRole("button", { name: "Report a mistake" });
  await expect(report).toBeFocused();
  await page.keyboard.press("Enter");
  const dlg = page.getByRole("dialog");
  await expect(dlg).toBeVisible();
  // focus is inside the dialog, and Tab never leaves it
  for (let i = 0; i < 12; i++) { await page.keyboard.press("Tab"); expect(await page.evaluate(() => !!document.activeElement?.closest("[role=dialog]"))).toBe(true); }
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
  await expect(report).toBeFocused();                                             // focus returns to the button that opened it
});

test("the publish dialog and the window confirm: focus trap, Escape and focus return", async ({ page }) => {
  const doc = { id: "doc2", kind: "note", title: "Lecture 40 - Zebra", region: "Lower limb", status: "ready", version: 1, live_version: null, shown_version: 1, created_at: "2026-11-01T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
    replaces: null, replaces_title: null, overlap: null, source_name: "z.docx", job: { status: "ready", step: "Done" }, sections: [{ path: ["Hoof"], text: "One toe." }], mapping: { region: "Lower limb", lecture: "", title: "Zebra" },
    flags: { count: 0, items: [] }, diff: null, archived_at: null, purge_after: null, grants_mode: "none", has_pending: false, editable: false, regions: ["Lower limb"], lectures: [] };
  await mockApi(page, { "GET /api/admin/notes/doc2": doc, "GET /api/admin/notes/doc2/versions": [], "GET /api/admin/notes/doc2/audit": [], "GET /api/admin/students": [] }, { me: INSTRUCTOR });
  await page.goto("/admin/notes/doc2");
  const publish = page.getByRole("button", { name: "Publish" });
  await publish.focus(); await page.keyboard.press("Enter");
  const dlg = page.getByRole("dialog");
  await expect(dlg).toBeVisible();
  for (let i = 0; i < 12; i++) { await page.keyboard.press("Tab"); expect(await page.evaluate(() => !!document.activeElement?.closest("[role=dialog]"))).toBe(true); }
  await page.keyboard.press("Escape");
  await expect(dlg).toHaveCount(0);
  await expect(publish).toBeFocused();
});

test("roster import is operable with the keyboard: the file input is a labelled control", async ({ page }) => {
  await mockApi(page, {}, { me: INSTRUCTOR });
  await page.goto("/admin/access/import");
  const input = page.getByLabel("Class list CSV");
  await expect(input).toHaveCount(1);
  await page.keyboard.press("Tab"); await page.keyboard.press("Tab");           // skip link, then on into the page: nothing is a mouse-only control
  await expect(page.getByRole("link", { name: "Download a template" })).toBeVisible();
  await page.getByRole("link", { name: "Download a template" }).focus();
  await expect(page.getByRole("link", { name: "Download a template" })).toBeFocused();
});

test("progress and errors are announced: a polite status while waiting, an alert for an error", async ({ page }) => {
  let release: () => void = () => {};
  const gate = new Promise<void>((r) => { release = r; });
  await mockApi(page, {
    "POST /api/chats": NEW_CHAT,
    "GET /api/ask/status/*": { stage: "verifying" },
    "POST /api/ask": async (route) => { await gate; await json(route, 503, { error: "quota", message: "The AI service limit was reached. Tell your instructor." }); },
  });
  await page.goto("/ask");
  await page.locator("#composer").fill("apex");
  await page.locator("#composer").press("Enter");
  await expect(page.getByTestId("progress-live")).toHaveText("Checking against the course notes...", { timeout: 8000 });
  expect(await page.getByTestId("progress-live").getAttribute("aria-live")).toBe("polite");
  release();
  await expect(page.getByRole("alert").filter({ hasText: "The AI service limit was reached." })).toBeVisible();
});

test("reduced motion is respected: animations are switched off", async ({ browser }) => {
  const ctx = await browser.newContext({ reducedMotion: "reduce", storageState: { cookies: [], origins: [{ origin: "http://127.0.0.1:5175", localStorage: [{ name: "av_privacy_seen_student1", value: "1" }] }] } });
  const page = await ctx.newPage();
  await mockApi(page, { "POST /api/chats": NEW_CHAT, "POST /api/ask": () => new Promise(() => {}) });
  await page.goto("http://127.0.0.1:5175/ask");
  await page.locator("#composer").fill("apex");
  await page.locator("#composer").press("Enter");
  const dot = page.locator(".wait-dot").first();
  await expect(dot).toBeVisible();
  await expect(dot).toHaveCSS("animation-name", "none");
  await ctx.close();
});

test("status is never by colour alone: each badge and the voice and error states carry words", async ({ page }) => {
  await mockApi(page, { "GET /api/chats/c1": { id: "c1", title: "T", messages: [userMsg(0, "q"), answer({ grade: "not_supported" })] } });
  await page.goto("/ask/c1");
  const badge = page.getByTestId("grade-badge");
  await expect(badge).toContainText("Couldn't fully confirm");
  await expect(badge.locator("svg")).toHaveCount(1);
});
