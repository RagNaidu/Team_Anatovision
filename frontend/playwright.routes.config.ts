import { defineConfig } from "@playwright/test";

// Route-mocked cases: the REAL API client (VITE_USE_MOCK=false) talking to responses that page.route() makes up, so every error contract
// (503 busy, 429, 503 quota, 403 password_change_required, 409 publish_window ...) can be tested without a backend.
// The first-use privacy notice is a modal: tests start with it already seen (one test clears this to check the notice itself).
const seen = (origin: string) => ({ cookies: [], origins: [{ origin, localStorage: ["student1", "student2", "inglis"].map((u) => ({ name: `av_privacy_seen_${u}`, value: "1" })) }] });

export default defineConfig({
  testDir: "./e2e-routes",
  timeout: 60_000,
  reporter: "list",
  outputDir: "test-results/pw-routes",
  use: { baseURL: "http://127.0.0.1:5175", channel: "chrome", viewport: { width: 1440, height: 900 }, storageState: seen("http://127.0.0.1:5175") },
  webServer: {
    command: "VITE_USE_MOCK=false npx vite --host 127.0.0.1 --port 5175 --strictPort",
    url: "http://127.0.0.1:5175",
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
