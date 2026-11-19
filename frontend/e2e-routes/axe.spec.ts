import { expect, test } from "@playwright/test";
import { INSTRUCTOR, answer, json, mockApi, userMsg } from "./helpers";
import { scan } from "../e2e-shared/axe";

// WCAG 2.1 AA, automated part (axe). Every violation is written to test-results/axe/; a serious or critical one fails the test.
const clean = async (page: import("@playwright/test").Page, name: string) => expect(await scan(page, name), `${name}: serious or critical axe violations`).toEqual([]);

test.describe("not signed in", () => {
  test("login", async ({ page }) => {
    await mockApi(page, {}, { signedIn: false });
    await page.goto("/login");
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
    await clean(page, "login");
  });
  test("privacy", async ({ page }) => {
    await mockApi(page, {}, { signedIn: false });
    await page.goto("/privacy");
    await expect(page.getByRole("heading", { name: "Privacy" })).toBeVisible();
    await clean(page, "privacy");
  });
  test("credits", async ({ page }) => {
    await mockApi(page, {}, { signedIn: false });
    await page.goto("/credits");
    await expect(page.getByRole("heading", { name: "Credits" })).toBeVisible();
    await clean(page, "credits");
  });
});

test("forced password change", async ({ page }) => {
  await mockApi(page, {}, { me: { id: "student1", name: "Student One", role: "student", must_change_password: true } });
  await page.goto("/ask");
  await expect(page.getByTestId("change-password")).toBeVisible();
  await clean(page, "forced-password-change");
});

test("Ask with every badge state, the thumbs and the report dialog", async ({ page }) => {
  const msgs = [userMsg(0, "q0"), answer({ id: "c1:1", markdown: "Answer one.", grade: "checked" }), userMsg(2, "q2"), answer({ id: "c1:3", markdown: "Answer two.", grade: "not_supported" }),
    userMsg(4, "q4"), answer({ id: "c1:5", markdown: "Answer three.", grade: "unverified" }), userMsg(6, "q6"), answer({ id: "c1:7", markdown: "Answer four.", grade: "off" })];
  await mockApi(page, { "GET /api/chats/c1": { id: "c1", title: "Grades", messages: msgs }, "POST /api/messages/c1:1/flag": { ok: true } });
  await page.goto("/ask/c1");
  await expect(page.getByTestId("grade-badge")).toHaveCount(3);
  await clean(page, "ask-badges");
  await page.getByRole("button", { name: "Report a mistake" }).first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await clean(page, "ask-report-dialog");
});

test("Ask: the empty state and a failed question", async ({ page }) => {
  await mockApi(page, { "POST /api/chats": { id: "c1", title: "New chat", updated_at: "2026-11-20T10:00:00Z" }, "POST /api/ask": (route) => json(route, 429, { error: "rate_limited", message: "x" }, { "retry-after": "5" }) });
  await page.goto("/ask");
  await expect(page.getByText("What would you like to know?")).toBeVisible();
  await clean(page, "ask-empty");
  await page.locator("#composer").fill("apex");
  await page.locator("#composer").press("Enter");
  await expect(page.getByText("You're asking quickly. Try again in 5 seconds.")).toBeVisible();
  await clean(page, "ask-error");
});

test.describe("a user who has not seen the notice", () => {
  test.use({ storageState: { cookies: [], origins: [] } });
  test("the first-use privacy notice", async ({ page }) => {
    await mockApi(page, {});
    await page.goto("/ask");
    await expect(page.getByTestId("privacy-notice")).toBeVisible();
    await clean(page, "privacy-notice");
  });
});

test("instructor: roster import preview and the publish dialog", async ({ page }) => {
  await mockApi(page, {
    "POST /api/admin/students/import": { import_id: "i1", total: 2, valid: 1, invalid: 1, rows: [{ row: 2, username: "anna.k", name: "Anna K", lectures: ["Lecture 08"], problems: [] }, { row: 3, username: "", name: "No Username", lectures: [], problems: ["The username is empty."] }] },
    "GET /api/admin/notes/doc2": { id: "doc2", kind: "note", title: "Lecture 40 - Zebra Anatomy", region: "Lower limb", status: "ready", version: 1, live_version: null, shown_version: 1, created_at: "2026-11-01T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
      replaces: null, replaces_title: null, overlap: null, source_name: "zebra.docx", job: { status: "ready", step: "Done" }, sections: [{ path: ["Hoof"], text: "One toe." }], mapping: { region: "Lower limb", lecture: "", title: "Zebra" },
      flags: { count: 0, items: [] }, diff: null, archived_at: null, purge_after: null, grants_mode: "none", has_pending: false, editable: false, regions: ["Lower limb"], lectures: [] },
    "GET /api/admin/notes/doc2/versions": [], "GET /api/admin/notes/doc2/audit": [], "GET /api/admin/students": [],
  }, { me: INSTRUCTOR });
  await page.goto("/admin/access/import");
  await page.getByLabel("Class list CSV").setInputFiles({ name: "c.csv", mimeType: "text/csv", buffer: Buffer.from("username,name\nanna.k,Anna\n,No\n") });
  await expect(page.getByTestId("import-preview")).toBeVisible();
  await clean(page, "roster-import");
  await page.goto("/admin/notes/doc2");
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await clean(page, "notes-publish-dialog");
});
