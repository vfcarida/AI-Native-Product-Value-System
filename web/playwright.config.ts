import { defineConfig, devices } from "@playwright/test";

const API_PORT = Number(process.env.PVS_E2E_API_PORT ?? "8013");
const WEB_PORT = Number(process.env.PVS_E2E_WEB_PORT ?? "3013");
const E2E_API_KEY = process.env.PVS_E2E_API_KEY ?? "pvs-e2e-test-key";

export default defineConfig({
  testDir: "./e2e",
  testIgnore: /oidc\.spec\.ts$/,
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 45_000,
  expect: {
    timeout: 12_000,
  },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    viewport: { width: 1440, height: 900 },
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [
    {
      command: "python e2e/start-backend.py",
      url: `http://127.0.0.1:${API_PORT}/health/ready`,
      reuseExistingServer: !process.env.CI && Boolean(process.env.PVS_E2E_REUSE_SERVER),
      timeout: 60_000,
      env: {
        ...process.env,
        PVS_E2E_API_PORT: String(API_PORT),
        PVS_E2E_API_KEY: E2E_API_KEY,
      },
    },
    {
      command: "node scripts/start-standalone.mjs",
      url: `http://127.0.0.1:${WEB_PORT}/dashboards`,
      reuseExistingServer: !process.env.CI && Boolean(process.env.PVS_E2E_REUSE_SERVER),
      timeout: 60_000,
      env: {
        ...process.env,
        HOSTNAME: "127.0.0.1",
        PORT: String(WEB_PORT),
        PVS_API_BASE_URL: `http://127.0.0.1:${API_PORT}`,
        PVS_WEB_PUBLIC_ORIGIN: `http://127.0.0.1:${WEB_PORT}`,
        PVS_WEB_SESSION_SECRET: "dev-local",
        PVS_ALLOW_DEV_LOGIN: "true",
        PVS_API_KEY: E2E_API_KEY,
      },
    },
  ],
});
