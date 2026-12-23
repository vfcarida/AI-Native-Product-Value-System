import { defineConfig, devices } from "@playwright/test";

const OIDC_PORT = Number(process.env.PVS_E2E_OIDC_PORT ?? "8019");
const API_PORT = Number(process.env.PVS_E2E_OIDC_API_PORT ?? "8014");
const WEB_PORT = Number(process.env.PVS_E2E_OIDC_WEB_PORT ?? "3014");
const CLIENT_ID = process.env.PVS_E2E_OIDC_CLIENT_ID ?? "pvs-web-portal";

export default defineConfig({
  testDir: "./e2e",
  testMatch: /oidc\.spec\.ts$/,
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 45_000,
  expect: {
    timeout: 12_000,
  },
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    viewport: { width: 1440, height: 900 },
  },
  projects: [
    {
      name: "chromium-oidc",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
  webServer: [
    {
      command: "python e2e/oidc_idp.py",
      url: `http://127.0.0.1:${OIDC_PORT}/healthz`,
      reuseExistingServer: false,
      timeout: 30_000,
      env: {
        ...process.env,
        PVS_E2E_OIDC_PORT: String(OIDC_PORT),
        PVS_E2E_OIDC_CLIENT_ID: CLIENT_ID,
      },
    },
    {
      command: "python e2e/start-backend-oidc.py",
      url: `http://127.0.0.1:${API_PORT}/health/ready`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        ...process.env,
        PVS_E2E_OIDC_PORT: String(OIDC_PORT),
        PVS_E2E_OIDC_API_PORT: String(API_PORT),
        PVS_E2E_OIDC_CLIENT_ID: CLIENT_ID,
      },
    },
    {
      command: "node scripts/start-standalone.mjs",
      url: `http://127.0.0.1:${WEB_PORT}/dashboards`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        ...process.env,
        HOSTNAME: "127.0.0.1",
        PORT: String(WEB_PORT),
        PVS_API_BASE_URL: `http://127.0.0.1:${API_PORT}`,
        PVS_WEB_PUBLIC_ORIGIN: `http://127.0.0.1:${WEB_PORT}`,
        PVS_WEB_SESSION_SECRET: "dev-local",
        PVS_WEB_COOKIE_SECURE: "false",
        PVS_ALLOW_DEV_LOGIN: "false",
        PVS_API_KEY: "",
        OIDC_ISSUER: `http://127.0.0.1:${OIDC_PORT}`,
        OIDC_CLIENT_ID: CLIENT_ID,
      },
    },
  ],
});
