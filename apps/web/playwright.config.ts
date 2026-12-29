import { defineConfig } from "@playwright/test";

// Expects the app to be running already (dev/start.sh) on the local demo database.
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  workers: 1,
  use: {
    launchOptions: { executablePath: process.env.CHROMIUM_PATH || undefined },
    baseURL: process.env.E2E_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    permissions: ["clipboard-read", "clipboard-write"],
  },
});
