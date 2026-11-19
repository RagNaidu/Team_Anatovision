import type { Page } from "@playwright/test";
export const WIDTHS = [{ w: 1280, h: 900 }, { w: 768, h: 1024 }, { w: 390, h: 844 }] as const;
export const OUT = "test-results/step6b/";

/** True when nothing makes the PAGE scroll sideways. The app shell never scrolls the window; the pane that scrolls (<main>) must not scroll sideways either. */
export async function overflowX(page: Page): Promise<{ doc: number; main: number }> {
  return page.evaluate(() => {
    const d = document.documentElement, m = document.getElementById("main");
    return { doc: d.scrollWidth - d.clientWidth, main: m ? m.scrollWidth - m.clientWidth : 0 };
  });
}
/** Visible buttons and links whose box is cut off by the viewport's right edge (clipped), ignoring elements inside a horizontally scrollable container. */
export async function clipped(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = [];
    const vw = window.innerWidth;
    document.querySelectorAll<HTMLElement>("button, a[href], input, select, textarea").forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0 || getComputedStyle(el).visibility === "hidden") return;
      if (el.closest(".sr-only") || el.classList.contains("sr-only")) return;
      for (let p: HTMLElement | null = el.parentElement; p; p = p.parentElement) { const o = getComputedStyle(p).overflowX; if ((o === "auto" || o === "scroll") && p.scrollWidth > p.clientWidth) return; }
      if (r.right > vw + 1 || r.left < -1) out.push(`${el.tagName.toLowerCase()} "${(el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 40)}" right=${Math.round(r.right)} of ${vw}`);
    });
    return out;
  });
}
