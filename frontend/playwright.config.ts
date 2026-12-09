import { defineConfig, devices } from "@playwright/test";

const backendUrl = process.env.API_BASE_URL || "http://127.0.0.1:8100";
const frontendUrl = "http://127.0.0.1:3100";

export default defineConfig({
  testDir: "./tests",
  webServer: [
    {
      command: `cd .. && ADMIN_PASSWORD=${process.env.ADMIN_PASSWORD || "ops-secret"} OMG_CLASSIFY_SINCE=${process.env.OMG_CLASSIFY_SINCE || "2026-12-09T00:00:00+09:00"} SYNC_POLL_MODE=fixture SYNC_POLL_ENABLED=false uv run --project backend uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port 8100`,
      url: `${backendUrl}/health`,
      reuseExistingServer: true,
    },
    {
      command: `API_BASE_URL=${backendUrl} npm run dev -- --hostname 127.0.0.1 --port 3100`,
      url: frontendUrl,
      reuseExistingServer: true,
    },
  ],
  use: { baseURL: frontendUrl, ...devices["Desktop Chrome"] },
});
