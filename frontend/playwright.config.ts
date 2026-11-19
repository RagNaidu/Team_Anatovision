import { defineConfig } from "@playwright/test";

// Smoke test against the mock front end (no backend needed). Uses the installed Google Chrome, so no browser download.
// The first-use privacy notice is a modal: tests start with it already seen (one test clears this to check the notice itself).
const seen = (origin: string) => ({ cookies: [], origins: [{ origin, localStorage: ["student1", "student2", "inglis"].map((u) => ({ name: `av_privacy_seen_${u}`, value: "1" })) }] });

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  reporter: "list",
  outputDir: "test-results/pw",          // Playwright empties its output folder at the start of a run: keep the screenshots (test-results/step6a) out of it
  use: { baseURL: "http://127.0.0.1:5174", channel: "chrome", viewport: { width: 1440, height: 900 }, storageState: seen("http://127.0.0.1:5174") },
  webServer: {
    command: "VITE_USE_MOCK=true npx vite --host 127.0.0.1 --port 5174 --strictPort",
    url: "http://127.0.0.1:5174",
    reuseExistingServer: true,
    timeout: 30_000,
  },
});
