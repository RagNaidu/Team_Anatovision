// Runs BEFORE `vite build` (npm run build). Fails the build when the environment would put the mock or a cross-origin API into production.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { envProblems, parseEnvFile } from "./buildGuards.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const env: Record<string, string | undefined> = {};
// vite also reads these files for a production build: later ones win
for (const f of [".env", ".env.production", ".env.production.local"]) {
  try { Object.assign(env, parseEnvFile(fs.readFileSync(path.join(root, f), "utf8"))); } catch { /* not there */ }
}
// .env.local is a developer's own file (git-ignored; it usually holds VITE_USE_MOCK=false for the dev server). A production build ignores VITE_USE_MOCK anyway
// (USE_MOCK is false whenever import.meta.env.DEV is false), so it only gets a warning. A server that builds has no .env.local.
try {
  const local = parseEnvFile(fs.readFileSync(path.join(root, ".env.local"), "utf8"));
  if (Object.keys(envProblems(local)).length) console.warn("warning: .env.local sets a development-only value (VITE_USE_MOCK or a cross-origin API). It has no effect on the production bundle, but remove it on a build server.");
} catch { /* not there */ }
for (const [k, v] of Object.entries(process.env)) if (k.startsWith("VITE_")) env[k] = v;
const problems = envProblems(env);
if (problems.length) {
  console.error("Production build refused:\n" + problems.map((p) => "  - " + p).join("\n"));
  process.exit(1);
}
console.log("build env ok: no VITE_USE_MOCK, API on the page's own origin");
