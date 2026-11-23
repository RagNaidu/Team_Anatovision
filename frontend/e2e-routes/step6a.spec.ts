import { expect, test } from "@playwright/test";
import { INSTRUCTOR, SHOTS, answer, ask, json, mockApi, userMsg } from "./helpers";

const NEW_CHAT = { id: "c1", title: "New chat", updated_at: "2026-11-20T10:00:00Z" };

test("503 busy: says so, tries again once after Retry-After, then the answer arrives", async ({ page }) => {
  let n = 0;
  const api = await mockApi(page, {
    "POST /api/chats": NEW_CHAT,
    "POST /api/ask": (route) => (++n === 1 ? json(route, 503, { error: "busy", message: "Lots of students are asking right now. Trying again in a few seconds.", request_id: "req-busy" }, { "retry-after": "2" }) : json(route, 200, answer())),
  });
  await ask(page, "What nerve passes through the carpal tunnel?");
  await expect(page.getByTestId("busy-note")).toContainText("Lots of students are asking right now. Trying again in 2 seconds");
  await page.screenshot({ path: SHOTS + "busy-state.png" });
  await expect(page.getByText("The median nerve passes through the carpal tunnel.")).toBeVisible({ timeout: 10_000 });
  expect(api.count("POST /api/ask")).toBe(2);
  expect(api.unmocked).toEqual([]);
});

test("503 busy twice: a Retry button, no third automatic try, and the question is still there", async ({ page }) => {
  let n = 0;
  const api = await mockApi(page, { "POST /api/chats": NEW_CHAT, "POST /api/ask": (route) => { n++; return json(route, 503, { error: "busy", message: "x", request_id: "req-busy-2" }, { "retry-after": "1" }); } });
  await ask(page, "What nerve passes through the carpal tunnel?");
  await expect(page.getByText("Lots of students are asking right now.").last()).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
  await expect(page.getByTestId("error-ref")).toHaveText("ref: req-busy-2");
  await expect(page.getByTestId("chat-scroll").getByText("What nerve passes through the carpal tunnel?")).toBeVisible();
  expect(n).toBe(2);
  void api;
});

test("429 says how long to wait", async ({ page }) => {
  await mockApi(page, { "POST /api/chats": NEW_CHAT, "POST /api/ask": (route) => json(route, 429, { error: "rate_limited", message: "Slow down.", request_id: "req-429" }, { "retry-after": "12" }) });
  await ask(page, "apex");
  await expect(page.getByText("You're asking quickly. Try again in 12 seconds.")).toBeVisible();
  await expect(page.getByTestId("error-ref")).toHaveText("ref: req-429");
  await page.screenshot({ path: SHOTS + "rate-limit.png" });
});

test("503 quota tells the student to tell the instructor", async ({ page }) => {
  await mockApi(page, { "POST /api/chats": NEW_CHAT, "POST /api/ask": (route) => json(route, 503, { error: "quota", message: "The AI service limit was reached. Tell your instructor." }) });
  await ask(page, "apex");
  await expect(page.getByText("The AI service limit was reached. Tell your instructor.")).toBeVisible();
});

test("a network failure has its own message", async ({ page }) => {
  await mockApi(page, { "POST /api/chats": NEW_CHAT, "POST /api/ask": (route) => route.abort("connectionrefused") });
  await ask(page, "apex");
  await expect(page.getByText("Can't reach the server. Check your connection and try again.")).toBeVisible();
});

test("401 on an ask: back to sign-in, and the question is kept for the box", async ({ page }) => {
  await mockApi(page, { "POST /api/chats": NEW_CHAT, "POST /api/ask": (route) => json(route, 401, { error: "Please sign in." }) });
  await ask(page, "What is the apex of the femoral triangle?");
  await expect(page).toHaveURL(/\/login/);
  expect(await page.evaluate(() => sessionStorage.getItem("av_draft"))).toBe("What is the apex of the femoral triangle?");
});

test("403 password_change_required shows the forced screen, checks the rules, then continues to the app", async ({ page }) => {
  let changed = false;
  const api = await mockApi(page, {
    "POST /api/chats": NEW_CHAT,
    "POST /api/ask": (route) => json(route, 403, { error: "password_change_required", message: "Change your password first." }),
    "POST /api/auth/change-password": (route) => { changed = true; return json(route, 200, { ok: true }); },
  });
  await ask(page, "apex");
  await expect(page.getByTestId("change-password")).toBeVisible();
  await page.screenshot({ path: SHOTS + "forced-password-change.png" });
  await expect(page.locator("#current-password")).toHaveCount(0);                      // the screen asks only for the new password and its confirmation
  await expect(page.getByLabel("New password", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Confirm new password", { exact: true })).toBeVisible();
  await page.fill("#new-password", "short");
  await page.fill("#confirm-password", "short");
  await page.getByRole("button", { name: "Save and continue" }).click();
  await expect(page.getByRole("alert")).toContainText("at least 10 characters");
  expect(changed).toBe(false);
  await page.fill("#new-password", "a-much-better-pw");
  await page.fill("#confirm-password", "a-much-better-pw");
  await page.getByRole("button", { name: "Save and continue" }).click();
  await expect(page.getByTestId("change-password")).toHaveCount(0);
  expect(api.last("POST /api/auth/change-password")?.body).toEqual({ new_password: "a-much-better-pw" });             // no current_password is sent
});

test("an account that /auth/me says must change its password gets the screen at once", async ({ page }) => {
  await mockApi(page, {}, { me: { id: "student1", name: "Student One", role: "student", must_change_password: true } });
  await page.goto("/ask");
  await expect(page.getByTestId("change-password")).toBeVisible();
});

test("the badge names what the answer was checked against: web page, reference text, or course notes", async ({ page }) => {
  const src = (n: number, type: string) => ({ n, type, title: "T", subtitle: "S", lecture_id: null, url: null, snippet: "x", retrieved_at: null, license: null });
  const msgs = [userMsg(0, "q0"), answer({ id: "c1:1", markdown: "Web answer.", grade: "checked", sources: [src(1, "wikipedia")], grade_basis: "web" }),
    userMsg(2, "q2"), answer({ id: "c1:3", markdown: "Reference answer.", grade: "checked", sources: [src(1, "openstax")], grade_basis: "reference" }),
    userMsg(4, "q4"), answer({ id: "c1:5", markdown: "Notes answer.", grade: "checked", sources: [src(1, "notes")], grade_basis: "notes" }),
    userMsg(6, "q6"), answer({ id: "c1:7", markdown: "Old saved web answer.", grade: "checked", sources: [src(1, "wikipedia")] }),
    userMsg(8, "q8"), answer({ id: "c1:9", markdown: "Web, not confirmed.", grade: "not_supported", sources: [src(1, "web")], grade_basis: "web" })];
  await mockApi(page, { "GET /api/chats/c1": { id: "c1", title: "Bases", messages: msgs } });
  await page.goto("/ask/c1");
  const badges = page.getByTestId("grade-badge");
  await expect(badges).toHaveCount(5);
  await expect(badges.nth(0)).toHaveText("Checked against the cited source");
  await expect(badges.nth(1)).toHaveText("Checked against the reference text");
  await expect(badges.nth(2)).toHaveText("Checked against course notes");
  await expect(badges.nth(3)).toHaveText("Checked against the cited source");      // no grade_basis in an older saved answer: worked out from its sources
  await expect(badges.nth(4)).toHaveText("Couldn't fully confirm this from the cited source. Check the link.");
});

test("every grade has its words and an icon; grade off has no badge", async ({ page }) => {
  const msgs = [userMsg(0, "q0"), answer({ id: "c1:1", markdown: "Answer one." , grade: "checked" }), userMsg(2, "q2"), answer({ id: "c1:3", markdown: "Answer two.", grade: "not_supported" }),
    userMsg(4, "q4"), answer({ id: "c1:5", markdown: "Answer three.", grade: "unverified" }), userMsg(6, "q6"), answer({ id: "c1:7", markdown: "Answer four.", grade: "off" })];
  await mockApi(page, { "GET /api/chats/c1": { id: "c1", title: "Grades", messages: msgs } });
  await page.goto("/ask/c1");
  const badges = page.getByTestId("grade-badge");
  await expect(badges).toHaveCount(3);
  await expect(badges.nth(0)).toHaveText("Checked against course notes");
  await expect(badges.nth(1)).toHaveText("Couldn't fully confirm this from the notes. Check the cited pages.");
  await expect(badges.nth(2)).toHaveText("Not verified. Check the notes.");
  for (const [i, name] of ["checked", "not-supported", "unverified", "off"].entries()) await page.getByRole("article", { name: "Answer" }).nth(i).screenshot({ path: `${SHOTS}badge-${name}.png` });
  await expect(page.getByRole("article", { name: "Answer" }).nth(3).getByTestId("grade-badge")).toHaveCount(0);
  for (let i = 0; i < 3; i++) await expect(badges.nth(i).locator("svg")).toHaveCount(1);          // an icon beside every badge text
});

test("thumbs and Report a mistake call the backend; pressing a thumb again takes it back", async ({ page }) => {
  const api = await mockApi(page, {
    "GET /api/chats/c1": { id: "c1", title: "Thumbs", messages: [userMsg(0, "q"), answer({ feedback: "down" })] },
    "POST /api/messages/c1:1/feedback": { ok: true },
    "POST /api/messages/c1:1/flag": { ok: true },
  });
  await page.goto("/ask/c1");
  const up = page.getByTestId("thumb-up"), down = page.getByTestId("thumb-down");
  await expect(down).toHaveAttribute("aria-pressed", "true");                    // the saved thumb is shown selected
  await up.click();
  await expect(up).toHaveAttribute("aria-pressed", "true");
  await expect(down).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByText("Thanks for the feedback.")).toBeVisible();
  expect(api.last("POST /api/messages/c1:1/feedback")?.body).toEqual({ value: "up" });
  await up.click();
  await expect(up).toHaveAttribute("aria-pressed", "false");
  expect(api.last("POST /api/messages/c1:1/feedback")?.body).toEqual({ value: "none" });
  await up.focus(); await page.keyboard.press("Enter");                             // keyboard accessible
  await expect(up).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "Report a mistake" }).click();
  await page.getByLabel("Anything to add? (optional)").fill("The ulnar nerve is not in the tunnel.");
  await page.getByRole("button", { name: "Send report" }).click();
  await expect(page.getByText("Thank you. Your report was sent to Dr. Inglis.")).toBeVisible();
  expect(api.last("POST /api/messages/c1:1/flag")?.body).toMatchObject({ comment: "The ulnar nerve is not in the tunnel." });
});

test("a long wait says it is taking longer than usual, without cancelling", async ({ page }) => {
  await page.clock.install();
  let release: () => void = () => {};
  const gate = new Promise<void>((r) => { release = r; });
  await mockApi(page, { "POST /api/chats": NEW_CHAT, "POST /api/ask": async (route) => { await gate; await json(route, 200, answer()); } });
  await ask(page, "apex");
  await expect(page.getByTestId("progress-row")).toBeVisible();            // the wait has started
  await expect(page.getByTestId("slow-note")).toHaveCount(0);
  await page.clock.fastForward(31_000);
  await expect(page.getByTestId("slow-note")).toHaveText("This is taking longer than usual...");
  release();
  await expect(page.getByText("The median nerve passes through the carpal tunnel.")).toBeVisible();
});

// ---- instructor ----
const publishedDoc = {
  id: "doc1", kind: "note", title: "Lecture 08 - The Femoral Triangle", region: "Lower limb", status: "published", version: 2, live_version: 2, shown_version: 2,
  created_at: "2026-11-01T10:00:00Z", updated_at: "2026-11-02T10:00:00Z", replaces: null, replaces_title: null, overlap: null, source_name: "lecture08.docx", job: null,
  sections: [{ path: ["The Femoral Triangle"], text: "Boundaries." }], mapping: { region: "Lower limb", lecture: "Lecture 08", title: "Lecture 08" }, flags: { count: 0, items: [] },
  diff: null, archived_at: null, purge_after: null, grants_mode: "all", has_pending: false, editable: true, regions: ["Lower limb"], lectures: ["Lecture 08"],
};
const WINDOW = { ask_status: true, version: "1.0", grader_mode: "label", publish_window: { window: "18:00-07:00", tz: "America/New_York", open: false }, chat_retention_days: 90, question_log_retention_days: 90, web_fallback: false, voice_note: "" };

test("Archive outside the window: 409, a confirm with the warning, then the call is repeated with override", async ({ page }) => {
  let archived = 0;
  const api = await mockApi(page, {
    "GET /api/meta": WINDOW,
    "GET /api/admin/notes/doc1": publishedDoc,
    "GET /api/admin/notes/doc1/versions": [], "GET /api/admin/notes/doc1/audit": [],
    "POST /api/admin/notes/doc1/archive": (route) => {
      archived++;
      const over = new URL(route.request().url()).searchParams.get("override") === "true";
      return over ? json(route, 200, { doc_id: "doc1", version: 2, granted: 0, flags_added: 0, fixes_to_recheck: 0, progress_moved: 0, restorable_until: "2026-12-20T10:00:00Z" })
                  : json(route, 409, { error: "publish_window", message: "Publishing is only allowed between 18:00 and 07:00 (America/New_York).", request_id: "req-win" });
    },
  }, { me: INSTRUCTOR });
  await page.goto("/admin/notes/doc1");
  await expect(page.getByTestId("publish-window")).toHaveText("Publishing is allowed 18:00-07:00 ET. It is closed right now.");
  await page.getByRole("button", { name: "Archive" }).first().click();
  await page.getByRole("dialog").getByRole("button", { name: "Archive" }).click();
  await expect(page.getByTestId("override-warning")).toHaveText("Students may briefly see unapproved text while the index is rebuilt. Only do this when no one is in the lab.");
  await page.screenshot({ path: SHOTS + "publish-window-dialog.png" });
  expect(archived).toBe(1);
  await page.getByRole("button", { name: "Publish anyway" }).click();
  await expect(page.getByText(/Archived\./)).toBeVisible();
  expect(archived).toBe(2);
  expect(api.calls.some((c) => c.key === "POST /api/admin/notes/doc1/archive")).toBe(true);
});

test("Cancelling the window dialog makes no second call", async ({ page }) => {
  let n = 0;
  await mockApi(page, {
    "GET /api/meta": WINDOW, "GET /api/admin/notes/doc1": publishedDoc, "GET /api/admin/notes/doc1/versions": [], "GET /api/admin/notes/doc1/audit": [],
    "POST /api/admin/notes/doc1/archive": (route) => { n++; return json(route, 409, { error: "publish_window", message: "Publishing is only allowed between 18:00 and 07:00 (America/New_York)." }); },
  }, { me: INSTRUCTOR });
  await page.goto("/admin/notes/doc1");
  await page.getByRole("button", { name: "Archive" }).first().click();
  await page.getByRole("dialog").getByRole("button", { name: "Archive" }).click();
  await page.getByRole("dialog", { name: "Outside the publishing window" }).getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("dialog", { name: "Outside the publishing window" })).toHaveCount(0);
  expect(n).toBe(1);
});

const CSV = "username,name,lectures\nanna.k,Anna K,L08\n,No Username,\nbad name!,Bad,\n";
const previewJson = (ok: boolean) => ({ import_id: "imp1", total: ok ? 2 : 3, valid: ok ? 2 : 1, invalid: ok ? 0 : 2, rows: [
  { row: 2, username: "anna.k", name: "Anna K", lectures: ["Lecture 08"], problems: [] },
  ...(ok ? [{ row: 3, username: "ben.l", name: "Ben L", lectures: [], problems: [] }] : [{ row: 3, username: "", name: "No Username", lectures: [], problems: ["The username is empty."] }, { row: 4, username: "bad name!", name: "Bad", lectures: [], problems: ["The username may use letters, digits, - _ and . only."] }]),
] });

test("Import students: a preview with errors cannot be confirmed", async ({ page }) => {
  const api = await mockApi(page, { "POST /api/admin/students/import": previewJson(false) }, { me: INSTRUCTOR });
  await page.goto("/admin/access/import");
  await expect(page.getByTestId("template-link")).toHaveAttribute("href", "/students-template.csv");
  await page.getByLabel("Class list CSV").setInputFiles({ name: "class.csv", mimeType: "text/csv", buffer: Buffer.from(CSV) });
  await expect(page.getByTestId("import-summary")).toContainText("1 of 3 rows are ready");
  await expect(page.getByTestId("import-preview")).toContainText("The username is empty.");
  await expect(page.getByRole("button", { name: /^Create/ })).toBeDisabled();
  await page.screenshot({ path: SHOTS + "import-preview.png" });
  expect(api.count("POST /api/admin/students/import/confirm")).toBe(0);
});

test("Import students: confirm, one warning, the passwords download exactly once and are not kept", async ({ page }) => {
  await mockApi(page, {
    "POST /api/admin/students/import": previewJson(true),
    "POST /api/admin/students/import/confirm": (route) => route.fulfill({ status: 200, contentType: "text/csv", body: "username,temporary_password\nanna.k,Zx9-Qp-4417\nben.l,Mn2-Rt-8803\n" }),
  }, { me: INSTRUCTOR });
  await page.goto("/admin/access/import");
  await page.getByLabel("Class list CSV").setInputFiles({ name: "class.csv", mimeType: "text/csv", buffer: Buffer.from(CSV) });
  await page.getByRole("button", { name: "Create 2 accounts" }).click();
  await expect(page.getByTestId("passwords-ready")).toContainText("Save this file now. These passwords are shown only once.");
  await expect(page.getByText("Zx9-Qp-4417")).toHaveCount(0);                                 // never shown on the page
  const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download the passwords (CSV)" }).click()]);
  expect(dl.suggestedFilename()).toMatch(/^temporary-passwords-\d{4}-\d{2}-\d{2}\.csv$/);
  await expect(page.getByRole("button", { name: "Downloaded" })).toBeDisabled();            // exactly once
  const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
  expect(stored).not.toContain("Zx9-Qp-4417");
  expect(await page.content()).not.toContain("Zx9-Qp-4417");
});

test("Reset password: asks first, then shows the new temporary password once", async ({ page }) => {
  await mockApi(page, {
    "GET /api/admin/students": [{ id: "s1", name: "Anna K", username: "anna.k", lecture_ids: [], guide_ids: [] }],
    "POST /api/admin/students/s1/reset-password": { username: "anna.k", temporary_password: "Qw3-Er-9921" },
  }, { me: INSTRUCTOR });
  await page.goto("/admin/access");
  await page.getByRole("button", { name: "Reset password" }).click();
  await expect(page.getByText("Reset Anna K's password?")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Reset password" }).click();
  await expect(page.getByTestId("temp-password")).toHaveText("Qw3-Er-9921");
  await page.screenshot({ path: SHOTS + "reset-password.png" });
  await page.getByRole("button", { name: "Done" }).click();
  await page.getByRole("button", { name: "Reset password" }).click();
  await expect(page.getByTestId("temp-password")).toHaveCount(0);                             // forgotten when the dialog closed
});

test("the review queue shows the grader details in words", async ({ page }) => {
  const grader = { question: "q", answer: "a", regenerated_answer: "b", cited_ids: ["n1"], grade: "not_supported", reason: "rewritten_not_fixed", grader_model: "gm", answer_model: "am", prompt_version: "g1", grader_mode: "label",
    grader: [{ overall: "fix", claims: [{ text: "The sheath holds lymph nodes.", supported: "partial", citation_correct: false, cited_ids: ["S1"], evidence_id: "" }], answers_question: true, out_of_scope_or_unsafe: false, feedback_for_regen: "Remove the lymph node claim.", error: "", model: "gm" }] };
  await mockApi(page, {
    "GET /api/admin/review": { total: 1, items: [{ id: "ac-1", type: "answer_check", status: "open", lecture: "", section: "", original_text: "The sheath holds lymph nodes.", ai_note: "Answer check: x", sources: [], grader }] },
  }, { me: INSTRUCTOR });
  await page.goto("/admin/review");
  await page.getByRole("button", { name: /The sheath holds lymph nodes/ }).first().click();
  await page.getByText("View grader details").click();
  await expect(page.getByTestId("grader-overall")).toHaveText("fix");
  await expect(page.locator("[data-claim-supported='partial']")).toContainText("Only partly supported · citation wrong or missing");
});
