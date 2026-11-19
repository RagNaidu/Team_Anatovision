import test from "node:test";
import assert from "node:assert/strict";
import { buildCredits, parseAttribution, parsePackageJson, parseRequirements } from "../src/lib/credits.ts";

const ATTRIBUTION = `# Attribution: OpenStax Anatomy and Physiology 2e

| | |
|---|---|
| **Title** | Anatomy and Physiology 2e |
| **Publisher** | OpenStax, Rice University |
| **Licence** | **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International (CC BY-NC-SA 4.0)**, https://creativecommons.org/licenses/by-nc-sa/4.0/ |
| **Book page** | https://openstax.org/details/books/anatomy-and-physiology-2e |
`;

test("the book comes from the ATTRIBUTION.md table, not from a typed title", () => {
  assert.deepEqual(parseAttribution(ATTRIBUTION), { title: "Anatomy and Physiology 2e", publisher: "OpenStax, Rice University", licence: "CC BY-NC-SA 4.0",
    licenceUrl: "https://creativecommons.org/licenses/by-nc-sa/4.0/", url: "https://openstax.org/details/books/anatomy-and-physiology-2e" });
  assert.equal(parseAttribution("# nothing here"), null);
});

test("frontend libraries come from package.json dependencies (not devDependencies), with a licence when known", () => {
  const libs = parsePackageJson({ dependencies: { react: "^18.3.1", clsx: "~2.1.1" } }, (n) => (n === "react" ? "MIT" : ""));
  assert.deepEqual(libs, [{ name: "clsx", version: "2.1.1", kind: "frontend", licence: "" }, { name: "react", version: "18.3.1", kind: "frontend", licence: "MIT" }]);
});

test("backend libraries come from requirements.txt; comments, blanks and -r lines are skipped", () => {
  const libs = parseRequirements("# header\n-r other.txt\n\nfastapi\nuvicorn[standard]>=0.30  # server\nopenai==1.2.3\n");
  assert.deepEqual(libs.map((l) => [l.name, l.version, l.kind]), [["fastapi", "", "backend"], ["openai", "1.2.3", "backend"], ["uvicorn", "0.30", "backend"]]);
});

test("buildCredits joins them, and keeps the earlier books when ATTRIBUTION.md is not available", () => {
  const prev = { books: [{ title: "Earlier Book", publisher: "P", licence: "L", licenceUrl: "", url: "" }], libraries: [] };
  const c = buildCredits({ attribution: null, pkg: { dependencies: { react: "^18" } }, requirements: "fastapi\n", previous: prev });
  assert.equal(c.books[0].title, "Earlier Book"); assert.deepEqual(c.libraries.map((l) => l.name), ["react", "fastapi"]);
  assert.equal(buildCredits({ attribution: ATTRIBUTION, pkg: {}, requirements: "" }).books[0].title, "Anatomy and Physiology 2e");
});

test("the generated credits.json is consistent with package.json and requirements.txt", async () => {
  const fs = await import("node:fs");
  const read = (p: string) => fs.readFileSync(new URL(p, import.meta.url), "utf8");
  const gen = JSON.parse(read("../src/generated/credits.json")) as { books: { title: string }[]; libraries: { name: string; kind: string }[] };
  const pkg = JSON.parse(read("../package.json")) as { dependencies: Record<string, string> };
  assert.deepEqual(gen.libraries.filter((l) => l.kind === "frontend").map((l) => l.name).sort(), Object.keys(pkg.dependencies).sort());
  assert.deepEqual(gen.libraries.filter((l) => l.kind === "backend").map((l) => l.name).sort(), parseRequirements(read("../../requirements.txt")).map((l) => l.name).sort());
  assert.ok(gen.books.length >= 1);
});
