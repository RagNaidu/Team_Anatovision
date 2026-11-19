import { expect, test, type Page } from "@playwright/test";
import { scan } from "../e2e-shared/axe";

// axe on the pages that need the mock's realistic data (Guide, Quiz, instructor screens). Serious and critical violations fail; all are written to test-results/axe/.
const clean = async (page: Page, name: string) => expect(await scan(page, name), `${name}: serious or critical axe violations`).toEqual([]);
async function login(page: Page, user: string) {
  await page.goto("/login");
  await page.fill("#username", user);
  await page.fill("#password", "anything");
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("student: Guide picker, a Guide station, the Quiz setup", async ({ page }) => {
  await login(page, "student1");
  await expect(page.getByText("What would you like to know?")).toBeVisible();
  await page.getByRole("link", { name: "Guide" }).first().click();
  await expect(page.getByRole("heading").first()).toBeVisible();
  await clean(page, "guide-picker");
  await page.goto("/guide/class-17/0");
  await expect(page.locator("#describe")).toBeVisible();
  await clean(page, "guide-station");
  await page.getByRole("link", { name: "Quiz" }).click();
  await expect(page.getByRole("button", { name: "Build quiz" })).toBeVisible();
  await clean(page, "quiz-setup");
});

test("student: a Quiz question", async ({ page }) => {
  await login(page, "student1");
  await page.getByRole("link", { name: "Quiz" }).click();
  await page.getByRole("button", { name: /^Lectures/ }).click();
  await page.getByRole("button", { name: "Select all" }).click();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Build quiz" }).click();
  await expect(page.getByText("Question 1 of 5")).toBeVisible({ timeout: 20_000 });
  await clean(page, "quiz-question");
});

test("instructor: Overview, review queue, Notes", async ({ page }) => {
  await login(page, "inglis");
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await expect(page.getByTestId("thumb-counts")).toBeVisible();
  await clean(page, "admin-overview");
  await page.getByRole("link", { name: "Review queue" }).click();
  await expect(page.getByRole("heading", { name: "Review queue" })).toBeVisible();
  await page.getByRole("list").getByRole("button").first().click();       // open the first item
  await expect(page.getByTestId("grader-details").or(page.getByRole("button", { name: /Dismiss/ })).first()).toBeVisible();
  await clean(page, "admin-review");
  await page.getByRole("link", { name: "Notes", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Notes" })).toBeVisible();
  await clean(page, "admin-notes");
});
