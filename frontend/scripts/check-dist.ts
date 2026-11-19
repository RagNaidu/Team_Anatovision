// Runs AFTER `vite build`. Fails when dist/ has a source map, a demo string, a forbidden host, or an index.html a strict CSP would block.
// Other http(s) hosts found in the bundle (for example links shown as text) are listed so they can be reviewed.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { distProblems, type DistFile } from "./buildGuards.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const dist = path.resolve(process.argv[2] ?? path.join(root, "dist"));
const TEXT = /\.(html|js|mjs|css|json|svg|txt|webmanifest|csv)$/i;
const files: DistFile[] = [];
(function walk(d: string) {
  for (const e of fs.readdirSync(d, { withFileTypes: true })) {
    const p = path.join(d, e.name);
    if (e.isDirectory()) walk(p);
    else files.push({ path: path.relative(dist, p), text: TEXT.test(e.name) ? fs.readFileSync(p, "utf8") : null });
  }
})(dist);
const r = distProblems(files);
const hosts = Object.entries(r.externalHosts);
if (hosts.length) console.log("external hosts named in dist/ (text or links, none loaded by the page unless listed as a problem):\n" + hosts.map(([h, f]) => `  ${h}  <- ${[...new Set(f)].slice(0, 3).join(", ")}`).join("\n"));
if (r.problems.length) { console.error("dist/ refused:\n" + r.problems.map((p) => "  - " + p).join("\n")); process.exit(1); }
console.log(`dist ok: ${files.length} files, no source maps, no demo strings, no forbidden hosts, index.html is CSP-clean`);
