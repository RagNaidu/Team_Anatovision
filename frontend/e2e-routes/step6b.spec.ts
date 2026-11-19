import { expect, test } from "@playwright/test";
import { mockApi } from "./helpers";

const META = (over: Record<string, unknown> = {}) => ({ ask_status: true, version: "1.0", grader_mode: "label", publish_window: null, chat_retention_days: 45, question_log_retention_days: 120, web_fallback: false,
  voice_note: "Voice input uses your browser's own speech service (Chrome, Edge or Safari).", ...over });

test("the privacy page is reachable from the login page without signing in, and reads the retention days from /api/meta", async ({ page }) => {
  await mockApi(page, { "GET /api/meta": META() }, { signedIn: false });
  await page.goto("/login");
  await page.getByRole("link", { name: "Privacy" }).click();
  await expect(page).toHaveURL(/\/privacy$/);
  await expect(page.getByRole("heading", { name: "Privacy" })).toBeVisible();
  await expect(page.getByTestId("privacy-kept")).toContainText("kept for 45 days");            // from meta
  await expect(page.getByTestId("privacy-kept")).toContainText("kept for 120 days");
  await expect(page.getByTestId("privacy-voice")).toContainText("browser's own speech service");   // the voice note from meta
  await expect(page.getByTestId("privacy-contact")).toContainText("Ask your course instructor.");  // VITE_PRIVACY_CONTACT unset: the default
  await expect(page.getByTestId("privacy-ai")).toContainText("BullsAI");
  await expect(page.getByTestId("privacy-ai")).not.toContainText("Wikipedia");                      // web_fallback is false
  await expect(page.getByRole("link", { name: "Back to sign in" })).toBeVisible();
});

test("with the web fallback on, the privacy page says keywords may go to Wikipedia", async ({ page }) => {
  await mockApi(page, { "GET /api/meta": META({ web_fallback: true }) }, { signedIn: false });
  await page.goto("/privacy");
  await expect(page.getByTestId("privacy-ai")).toContainText("Wikipedia");
});

test("a link to Privacy and Credits is on the login page, the sidebar and the info pages", async ({ page }) => {
  await mockApi(page, {}, { signedIn: false });
  await page.goto("/login");
  await expect(page.getByRole("navigation", { name: "About this site" }).getByRole("link", { name: "Credits" })).toBeVisible();
  await page.goto("/credits");
  await expect(page.getByRole("navigation", { name: "About this site" }).getByRole("link", { name: "Privacy" })).toBeVisible();
  await mockApi(page, {});   // signed in
  await page.goto("/ask");
  await expect(page.getByTestId("app-sidebar").getByRole("link", { name: "Privacy" })).toBeVisible();
  await expect(page.getByTestId("app-sidebar").getByRole("link", { name: "Credits" })).toBeVisible();
});

test.describe("first use", () => {
  test.use({ storageState: { cookies: [], origins: [] } });
  test("the notice shows once for this user, with the retention days from meta, and not again after 'I understand'", async ({ page }) => {
    await mockApi(page, { "GET /api/meta": META() });
    await page.goto("/ask");
    const notice = page.getByTestId("privacy-notice");
    await expect(notice).toBeVisible();
    await expect(notice).toContainText("Chat history is kept for 45 days");
    await expect(notice).toContainText("120 days");
    await expect(notice).toContainText("Do not enter personal or health information.");
    await page.getByRole("button", { name: "I understand" }).click();
    await expect(notice).toHaveCount(0);
    expect(await page.evaluate(() => localStorage.getItem("av_privacy_seen_student1"))).toBe("1");
    await page.reload();
    await expect(page.getByText("What would you like to know?")).toBeVisible();
    await expect(page.getByTestId("privacy-notice")).toHaveCount(0);
  });
  test("blocked storage does not break the app: the notice simply shows again", async ({ page }) => {
    await page.addInitScript(() => {            // storage fails for the privacy key only (the sign-in hint still works)
      const get = Storage.prototype.getItem, set = Storage.prototype.setItem;
      Storage.prototype.getItem = function (k: string) { if (k.startsWith("av_privacy")) throw new Error("blocked"); return get.call(this, k); };
      Storage.prototype.setItem = function (k: string, v: string) { if (k.startsWith("av_privacy")) throw new Error("blocked"); return set.call(this, k, v); };
    });
    await mockApi(page, {});
    await page.goto("/ask");
    await expect(page.getByTestId("privacy-notice")).toBeVisible();
    await page.getByRole("button", { name: "I understand" }).click();
    await expect(page.getByTestId("privacy-notice")).toHaveCount(0);
  });
});

test("Credits names the book from the notes metadata, the licence, and the libraries from package.json", async ({ page }) => {
  await mockApi(page, {}, { signedIn: false });
  await page.goto("/credits");
  await expect(page.getByTestId("credits-books")).toContainText("Anatomy and Physiology 2e");
  await expect(page.getByTestId("credits-books")).toContainText("CC BY-NC-SA 4.0");
  await expect(page.getByTestId("credits-notes")).toContainText("Dr. Stuart Inglis");
  await expect(page.getByTestId("credits-libraries")).toContainText("react");
  await expect(page.getByTestId("credits-libraries")).toContainText("fastapi");
  await expect(page.getByText("non-commercial", { exact: false }).first()).toBeVisible();
});

test("voice is off until the person turns it on; a browser that cannot recognise speech on the device gets the private-use message", async ({ page }) => {
  await page.addInitScript(() => { Object.defineProperty(window, "SpeechRecognition", { value: class { start() {} stop() {} abort() {} }, configurable: true }); });     // no SpeechRecognition.available(): cannot prove it is local
  await mockApi(page, {});
  await page.goto("/ask");
  await expect(page.getByTestId("voice-off")).toBeVisible();
  await expect(page.getByTestId("mic-button")).toHaveCount(0);
  await page.getByTestId("voice-off").click();
  await page.getByTestId("voice-switch").click();
  await expect(page.getByTestId("voice-private-note")).toHaveText("Voice input isn't available privately in this browser. Type your question instead.");
  await expect(page.getByTestId("voice-unavailable")).toBeDisabled();
});
