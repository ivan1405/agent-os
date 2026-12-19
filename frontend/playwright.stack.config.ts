import { defineConfig, devices } from "@playwright/test";

/**
 * The brief's workflows through the UI against a running stack, signed in with the development
 * accounts. Journey 3 imports the built-in sample sessions, so start the stack with
 * `AGENTOS_INGESTION_FIXTURES=on make up PROFILES="*"`. Not part of `npm run e2e`, which uses mocks.
 */
export default defineConfig({
  testDir: "./e2e-stack",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 20_000 },
  reporter: [["list"]],
  outputDir: "test-results/stack",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.AGENTOS_STACK_URL ?? "http://127.0.0.1:8080",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
