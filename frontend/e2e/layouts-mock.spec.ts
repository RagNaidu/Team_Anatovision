import { expect, test, type Page } from "@playwright/test";
import { OUT, WIDTHS, clipped, overflowX } from "../e2e-shared/layout";

// Guide, Quiz and the review queue at three widths (the mock backend has realistic data for them). Screenshots: test-results/step6b/.
async function shoot(page: Page, name: string) {
  const o = await overflowX(page);
  expect(o.doc, `${name}: the page scrolls sideways`).toBeLessThanOrEqual(0);
  expect(o.main, `${name}: the main pane scrolls sideways`).toBeLessThanOrEqual(0);
  expect(await clipped(page), `${name}: controls cut off by the edge`).toEqual([]);
  await page.screenshot({ path: `${OUT}${name}-${page.viewportSize()!.width}.png` });
}
async function login(page: Page, user: string) {
  await page.goto("/login");
  await page.fill("#username", user);
  await page.fill("#password", "anything");
  await page.getByRole("button", { name: "Sign in" }).click();
}

for (const { w, h } of WIDTHS) {
  test.describe(`${w}px`, () => {
    test.use({ viewport: { width: w, height: h } });
    test("Guide station and Quiz question", async ({ page }) => {
      await login(page, "student1");
      await expect(page.getByText("What would you like to know?")).toBeVisible();
      await page.goto("/guide/class-17/0");
      await expect(page.locator("#describe")).toBeVisible();
      await shoot(page, "guide-station");
      await page.goto("/quiz");
      await page.getByRole("button", { name: /^Lectures/ }).click();
      await page.getByRole("button", { name: "Select all" }).click();
      await page.keyboard.press("Escape");
      await page.getByRole("button", { name: "Build quiz" }).click();
      await expect(page.getByText("Question 1 of 5")).toBeVisible({ timeout: 20_000 });
      await shoot(page, "quiz-question");
    });
    test("professor review queue", async ({ page }) => {
      await login(page, "inglis");
      await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
      await page.goto("/admin/review");
      await expect(page.getByRole("heading", { name: "Review queue" })).toBeVisible();
      await expect(page.getByText(/\d+ items?$/)).toBeVisible();                 // the list has loaded, not the placeholders
      await shoot(page, "review-queue");
    });
  });
}
