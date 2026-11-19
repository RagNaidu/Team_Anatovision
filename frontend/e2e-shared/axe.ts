import AxeBuilder from "@axe-core/playwright";
import fs from "node:fs";
import type { Page } from "@playwright/test";

const DIR = "test-results/axe/";
export interface Found { page: string; id: string; impact: string; help: string; nodes: number; example: string; targets: string[] }

/** Runs axe (WCAG 2.0/2.1 A and AA rules) on the page as it is now. Every violation is appended to test-results/axe/<name>.json; returns the serious and critical ones. */
export async function scan(page: Page, name: string, include?: string): Promise<Found[]> {
  let b = new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]);
  if (include) b = b.include(include);
  const r = await b.analyze();
  const all: Found[] = r.violations.map((v) => ({ page: name, id: v.id, impact: v.impact ?? "minor", help: v.help, nodes: v.nodes.length, example: v.nodes[0]?.html.slice(0, 200) ?? "", targets: v.nodes.slice(0, 3).map((n) => n.target.join(" ")) }));
  fs.mkdirSync(DIR, { recursive: true });
  fs.writeFileSync(`${DIR}${name.replace(/[^a-z0-9-]+/gi, "_")}.json`, JSON.stringify(all, null, 1));
  return all.filter((v) => v.impact === "serious" || v.impact === "critical");
}
