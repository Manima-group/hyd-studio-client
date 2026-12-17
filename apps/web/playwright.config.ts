import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests run the real stack: the Python API (against a throwaway database prepared by
 * e2e/global-setup.ts) and the production Next.js build. Required environment:
 *   E2E_DATABASE_URL   a PostgreSQL database that may be wiped, e.g. postgresql+psycopg://user:pass@localhost:5432/hyd_e2e
 *   HYD_SECRET_KEY     any random string of 32+ characters
 * Optional: E2E_PASSWORD (synthetic password for the sample accounts), CHROME_PATH (use an installed Chrome).
 */
const API_PORT = Number(process.env.E2E_API_PORT ?? 8010);
const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 3010);
const apiEnv = {
  HYD_ENVIRONMENT: "test",
  HYD_DATABASE_URL: process.env.E2E_DATABASE_URL ?? "",
  HYD_SECRET_KEY: process.env.HYD_SECRET_KEY ?? "",
  HYD_COOKIE_SECURE: "false",
  HYD_JOBS_INLINE: "true",
  HYD_STORAGE_BACKEND: "local",
  HYD_LOCAL_STORAGE_DIR: "./var/e2e-storage",
  HYD_ALLOWED_ORIGINS: `["http://localhost:${WEB_PORT}"]`,
  HYD_PORTAL_BASE_URL: `http://localhost:${WEB_PORT}/p`,
};

export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: `http://localhost:${WEB_PORT}`,
    trace: "retain-on-failure",
    launchOptions: process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {},
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: `.venv/bin/uvicorn hyd.main:create_app --factory --port ${API_PORT}`,
      cwd: "../api",
      url: `http://localhost:${API_PORT}/health`,
      env: apiEnv,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `npx next start -p ${WEB_PORT}`,
      url: `http://localhost:${WEB_PORT}/login`,
      env: { HYD_API_ORIGIN: `http://localhost:${API_PORT}` },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});

export { API_PORT, apiEnv };
