import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end smoke test against a running stack (make up).
 *
 *   E2E_BASE_URL   where the web app is served (inside the compose network: http://web:8080)
 *   E2E_PASSWORD   password of the e2e-admin / e2e-analyst accounts, created by `make e2e`
 *
 * One worker, tests in order: they share one database and the flow builds on itself.
 */
export default defineConfig({
  testDir: "./tests",
  outputDir: "./results/artifacts",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  forbidOnly: !!process.env.CI,
  reporter: [["list"], ["html", { outputFolder: "./results/report", open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8080",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
