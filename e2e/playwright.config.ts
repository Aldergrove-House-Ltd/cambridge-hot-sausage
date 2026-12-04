import { defineConfig, devices } from "@playwright/test";

import { BACKEND_URL, FRONTEND_URL, STUBS_URL } from "./scripts/env.mjs";

/**
 * End-to-end tests for The Hot Sausage Company.
 *
 * `npm test` starts its own stack and tears it down afterwards:
 *   stubs     127.0.0.1:8199  Google Places / Nominatim stand-ins
 *   backend   127.0.0.1:8100  Django on a fresh SQLite DB in e2e/.state
 *   frontend  localhost:3100  production `next build` + standalone server
 * Payments go through Stripe's real hosted Checkout in test mode.
 */
const reuse = Boolean(process.env.E2E_REUSE);

export default defineConfig({
  testDir: "./tests",
  outputDir: "./test-results",
  // Stripe-hosted pages are slow to load and redirect (~15 s a payment).
  timeout: 120_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: Number(process.env.E2E_WORKERS || 4),
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL: FRONTEND_URL,
    locale: "en-GB",
    timezoneId: "Europe/London",
    viewport: { width: 1280, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    actionTimeout: 20_000,
    navigationTimeout: 45_000,
  },
  projects: [
    { name: "setup", testMatch: /setup\/.*\.setup\.ts/ },
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], locale: "en-GB", timezoneId: "Europe/London" },
      dependencies: ["setup"],
      testIgnore: /setup\//,
    },
  ],
  webServer: [
    {
      command: "node scripts/stubs.mjs",
      url: `${STUBS_URL}/health`,
      reuseExistingServer: reuse,
      timeout: 15_000,
    },
    {
      command: "node scripts/backend.mjs",
      url: `${BACKEND_URL}/api/v1/events/config`,
      reuseExistingServer: reuse,
      timeout: 120_000,
      stderr: "pipe",
    },
    {
      command: "node scripts/frontend.mjs",
      url: `${FRONTEND_URL}/`,
      reuseExistingServer: reuse,
      timeout: 600_000,
      stderr: "pipe",
    },
  ],
});
