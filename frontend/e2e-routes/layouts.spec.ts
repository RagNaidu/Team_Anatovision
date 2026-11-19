import { expect, test, type Page } from "@playwright/test";
import { INSTRUCTOR, answer, json, mockApi, userMsg } from "./helpers";
import { OUT, WIDTHS, clipped, overflowX } from "../e2e-shared/layout";

// Screenshots at 1280, 768 and 390 px (test-results/step6b/, git-ignored) and two mechanical checks: no sideways page scroll, no button or link cut off by the edge.
async function shoot(page: Page, name: string) {
  const o = await overflowX(page);
  expect(o.doc, `${name}: the page scrolls sideways`).toBeLessThanOrEqual(0);
  expect(o.main, `${name}: the main pane scrolls sideways`).toBeLessThanOrEqual(0);
  expect(await clipped(page), `${name}: controls cut off by the edge`).toEqual([]);
  await page.screenshot({ path: `${OUT}${name}-${page.viewportSize()!.width}.png` });
}
const LONG = "The femoral triangle is bounded above by the inguinal ligament, medially by the adductor longus and laterally by the sartorius. ".repeat(6);
const ROWS = Array.from({ length: 12 }, (_, i) => ({ row: i + 2, username: `student.with.a.fairly.long.username.${i}`, name: `Student Number ${i} With A Long Name`, lectures: ["Lecture 08 - The Femoral Triangle", "Lecture 09 - The Hand"], problems: i === 3 ? ["The username is empty."] : [] }));
const doc = { id: "doc2", kind: "note", title: "Lecture 40 - Zebra Anatomy and a Rather Long Title For Narrow Screens", region: "Lower limb", status: "ready", version: 1, live_version: null, shown_version: 1, created_at: "2026-11-01T10:00:00Z", updated_at: "2026-11-02T10:00:00Z",
  replaces: null, replaces_title: null, overlap: null, source_name: "z.docx", job: { status: "ready", step: "Done" }, sections: [{ path: ["Hoof", "Digits"], text: "One toe." }], mapping: { region: "Lower limb", lecture: "", title: "Zebra" },
  flags: { count: 0, items: [] }, diff: null, archived_at: null, purge_after: null, grants_mode: "none", has_pending: false, editable: false, regions: ["Lower limb"], lectures: [] };

for (const { w, h } of WIDTHS) {
  test.describe(`${w}px`, () => {
    test.use({ viewport: { width: w, height: h } });

    test("login", async ({ page }) => {
      await mockApi(page, {}, { signedIn: false });
      await page.goto("/login");
      await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
      await shoot(page, "login");
    });

    test("Ask: a long answer with a badge, the thumbs and a source", async ({ page }) => {
      await mockApi(page, { "GET /api/chats/c1": { id: "c1", title: "The femoral triangle and everything around it", messages: [userMsg(0, "What are the boundaries of the femoral triangle and what does it contain?"),
        answer({ markdown: `${LONG}\n\n**Contents**\n- The femoral nerve, artery and vein [1].\n- Lymph nodes and the femoral sheath [1].\n\n${LONG}`, grade: "not_supported",
          sources: [{ n: 1, type: "notes", title: "Lecture notes", subtitle: "Lecture 08, The Femoral Triangle", lecture_id: null, url: null, snippet: "The femoral triangle contains the nerve, artery and vein.", retrieved_at: null, license: null }] })] } });
      await page.goto("/ask/c1");
      await expect(page.getByTestId("grade-badge")).toBeVisible();
      await shoot(page, "ask-long-answer");
    });

    test("roster import with a wide preview table", async ({ page }) => {
      await mockApi(page, { "POST /api/admin/students/import": { import_id: "i1", total: ROWS.length, valid: ROWS.length - 1, invalid: 1, rows: ROWS } }, { me: INSTRUCTOR });
      await page.goto("/admin/access/import");
      await page.getByLabel("Class list CSV").setInputFiles({ name: "c.csv", mimeType: "text/csv", buffer: Buffer.from("username\nx\n") });
      await expect(page.getByTestId("import-preview")).toBeVisible();
      await shoot(page, "roster-import");
    });

    test("the publish dialog", async ({ page }) => {
      await mockApi(page, { "GET /api/admin/notes/doc2": doc, "GET /api/admin/notes/doc2/versions": [], "GET /api/admin/notes/doc2/audit": [],
        "GET /api/admin/students": [{ id: "s1", name: "Anna K", username: "anna.k", lecture_ids: [], guide_ids: [] }] }, { me: INSTRUCTOR });
      await page.goto("/admin/notes/doc2");
      await page.getByRole("button", { name: "Publish" }).click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await shoot(page, "publish-dialog");
    });

    test("the window confirm", async ({ page }) => {
      await mockApi(page, { "GET /api/admin/notes/doc3": { ...doc, id: "doc3", status: "published", live_version: 1, editable: true, job: null }, "GET /api/admin/notes/doc3/versions": [], "GET /api/admin/notes/doc3/audit": [],
        "POST /api/admin/notes/doc3/archive": (route) => json(route, 409, { error: "publish_window", message: "Publishing is only allowed between 18:00 and 07:00 (America/New_York)." }) }, { me: INSTRUCTOR });
      await page.goto("/admin/notes/doc3");
      await page.getByRole("button", { name: "Archive" }).first().click();
      await page.getByRole("dialog").getByRole("button", { name: "Archive" }).click();
      await expect(page.getByTestId("override-warning")).toBeVisible();
      await shoot(page, "window-confirm");
    });
  });
}
