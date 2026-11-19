// Writes src/generated/credits.json from package.json, ../requirements.txt and (when present) ../data/raw/open_text/ATTRIBUTION.md.
// Run: npm run credits   (the build runs it first). data/ is not in the repository, so when the file is missing the books of the last run are kept.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { buildCredits, type Credits } from "../src/lib/credits.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (p: string) => { try { return fs.readFileSync(p, "utf8"); } catch { return null; } };
const out = path.join(root, "src/generated/credits.json");
const previous = (() => { try { return JSON.parse(fs.readFileSync(out, "utf8")) as Credits; } catch { return null; } })();
const pkg = JSON.parse(fs.readFileSync(path.join(root, "package.json"), "utf8"));
const licenceOf = (name: string) => { try { return String(JSON.parse(fs.readFileSync(path.join(root, "node_modules", name, "package.json"), "utf8")).license ?? ""); } catch { return ""; } };
const credits = buildCredits({
  attribution: read(path.join(root, "../data/raw/open_text/ATTRIBUTION.md")), pkg, requirements: read(path.join(root, "../requirements.txt")) ?? "",
  licenceOf, previous,
});
if (credits.books.length === 0) { console.error("No book metadata found: data/raw/open_text/ATTRIBUTION.md is missing and there is no earlier credits.json."); process.exit(1); }
fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, JSON.stringify(credits, null, 2) + "\n");
console.log(`credits: ${credits.books.length} book(s), ${credits.libraries.length} libraries -> src/generated/credits.json`);
