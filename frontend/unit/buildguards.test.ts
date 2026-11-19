import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { distProblems, envProblems, externalHosts, indexHtmlProblems, parseEnvFile } from "../scripts/buildGuards.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const cleanEnv = () => { const e = { ...process.env }; for (const k of Object.keys(e)) if (k.startsWith("VITE_")) delete e[k]; return e; };

test("a production build fails if VITE_USE_MOCK is set to anything", () => {
  assert.equal(envProblems({}).length, 0);
  assert.match(envProblems({ VITE_USE_MOCK: "true" })[0], /VITE_USE_MOCK is set/);
  assert.equal(envProblems({ VITE_USE_MOCK: "false" }).length, 1);              // "false" is still set: unset it
});

test("the API must be on the page's own origin unless that is allowed explicitly", () => {
  assert.equal(envProblems({ VITE_API_URL: "" }).length, 0);                    // the default: same origin
  assert.equal(envProblems({ VITE_API_URL: "/prefix" }).length, 0);             // a path on the same origin is fine
  assert.match(envProblems({ VITE_API_URL: "https://api.example.edu" })[0], /another origin/);
  assert.match(envProblems({ VITE_API_BASE: "http://localhost:8000" })[0], /VITE_API_BASE/);
  assert.equal(envProblems({ VITE_API_URL: "https://api.example.edu", VITE_ALLOW_CROSS_ORIGIN_API: "1" }).length, 0);
});

test(".env files are read without comments or quotes", () => {
  assert.deepEqual(parseEnvFile("# c\nVITE_A=1\nexport VITE_B=\"two\"\n\nBAD LINE\n"), { VITE_A: "1", VITE_B: "two" });
});

test("a clean dist passes; a source map, a demo string or a CDN fails", () => {
  const html = '<!doctype html><html><head><link rel="icon" href="/favicon.svg"><script type="module" crossorigin src="/assets/index-1.js"></script></head><body><div id="root"></div></body></html>';
  const ok = distProblems([{ path: "index.html", text: html }, { path: "assets/index-1.js", text: "const a=1;" }, { path: "assets/f.woff2", text: null }]);
  assert.deepEqual(ok.problems, []);
  assert.ok(distProblems([{ path: "assets/a.js.map", text: null }]).problems[0].includes("source map was emitted"));
  assert.ok(distProblems([{ path: "assets/a.js", text: "x\n//# sourceMappingURL=a.js.map" }]).problems[0].includes("sourceMappingURL"));
  for (const bad of ["login('student1')", 'user="inglis"', "av_mock_session", "Any password works", "Temp-Pass-5678", "import.meta.env.VITE_USE_MOCK", "DEMO MODE"])
    assert.ok(distProblems([{ path: "assets/a.js", text: bad }]).problems.length >= 1, bad);
  assert.deepEqual(distProblems([{ path: "assets/a.js", text: "Dr. Inglis is reviewing this line." }]).problems, []);          // real text, not the demo account
  assert.ok(distProblems([{ path: "assets/a.css", text: "@import url(https://fonts.googleapis.com/css?family=Inter)" }]).problems[0].includes("fonts.googleapis.com"));
  assert.ok(distProblems([{ path: "assets/a.js", text: 'src="https://cdn.jsdelivr.net/npm/x"' }]).problems.length >= 1);
});

test("other hosts named in text are listed, not failed", () => {
  const r = distProblems([{ path: "assets/a.js", text: "see https://openstax.org/books and https://creativecommons.org/licenses/by-nc-sa/4.0/" }]);
  assert.deepEqual(r.problems, []); assert.deepEqual(Object.keys(r.externalHosts).sort(), ["creativecommons.org", "openstax.org"]);
  assert.deepEqual(externalHosts("no urls here"), []);
});

test("index.html: no inline script, no inline handler, nothing from another origin", () => {
  assert.ok(indexHtmlProblems("<script>alert(1)</script>")[0].includes("inline <script>"));
  assert.ok(indexHtmlProblems('<script src="https://cdn.example.com/a.js"></script>').some((p) => p.includes("another origin")));
  assert.ok(indexHtmlProblems('<body onload="x()">').some((p) => p.includes("event handler")));
  assert.ok(indexHtmlProblems('<link rel="stylesheet" href="https://fonts.googleapis.com/css">').some((p) => p.includes("another origin")));
  assert.deepEqual(indexHtmlProblems('<link rel="icon" href="/favicon.svg"><script type="module" src="/src/main.tsx"></script>'), []);
});

test("check-build-env.ts exits 1 for the mock or a cross-origin API and 0 for a clean environment", () => {
  const run = (extra: Record<string, string>) => spawnSync("node", ["scripts/check-build-env.ts"], { cwd: root, env: { ...cleanEnv(), ...extra }, encoding: "utf8" });
  assert.equal(run({}).status, 0);
  assert.equal(run({ VITE_USE_MOCK: "true" }).status, 1);
  assert.equal(run({ VITE_API_URL: "https://elsewhere.example.org" }).status, 1);
  assert.equal(run({ VITE_API_URL: "https://elsewhere.example.org", VITE_ALLOW_CROSS_ORIGIN_API: "1" }).status, 0);
});

test("check-dist.ts exits 1 for a dist with a source map and 0 for a clean one", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "av-dist-"));
  fs.writeFileSync(path.join(dir, "index.html"), '<!doctype html><script type="module" src="/a.js"></script>');
  fs.writeFileSync(path.join(dir, "a.js"), "console.log(1)");
  const run = () => spawnSync("node", ["scripts/check-dist.ts", dir], { cwd: root, encoding: "utf8" });
  assert.equal(run().status, 0);
  fs.writeFileSync(path.join(dir, "a.js.map"), "{}");
  assert.equal(run().status, 1);
  fs.rmSync(dir, { recursive: true, force: true });
});

test("the real production bundle: built here, no mock, no demo accounts, no source maps, no third-party hosts, no inline script", () => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "av-build-"));
  execFileSync("npx", ["vite", "build", "--outDir", out, "--emptyOutDir"], { cwd: root, env: cleanEnv(), stdio: "pipe" });
  const r = spawnSync("node", ["scripts/check-dist.ts", out], { cwd: root, encoding: "utf8" });
  assert.equal(r.status, 0, r.stdout + r.stderr);
  const all = fs.readdirSync(path.join(out, "assets")).filter((f) => f.endsWith(".js")).map((f) => fs.readFileSync(path.join(out, "assets", f), "utf8")).join("\n");
  for (const w of ["student1", "student2", "av_mock_session", "Any password works", "Temp-Pass"]) assert.ok(!all.includes(w), w);      // mock.ts is tree-shaken out
  assert.ok(!fs.readdirSync(path.join(out, "assets")).some((f) => f.endsWith(".map")));
  const html = fs.readFileSync(path.join(out, "index.html"), "utf8");
  assert.deepEqual(indexHtmlProblems(html), []);
  fs.rmSync(out, { recursive: true, force: true });
});
