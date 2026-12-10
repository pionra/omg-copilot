import { defineConfig, devices } from "@playwright/test";

// The launcher supplies E2E_PORT_BASE so every config load (including worker
// processes) uses the same isolated pair of ports.
const portBase = Number(process.env.E2E_PORT_BASE || 8100);
const backendPort = Number(process.env.E2E_BACKEND_PORT || portBase);
const frontendPort = Number(process.env.E2E_FRONTEND_PORT || portBase + 1);
const backendUrl = process.env.E2E_API_BASE_URL || `http://127.0.0.1:${backendPort}`;
const frontendUrl = `http://127.0.0.1:${frontendPort}`;

export default defineConfig({
  testDir: "./tests",
  webServer: [
    {
      command: `cd .. && ADMIN_PASSWORD=${process.env.ADMIN_PASSWORD || "ops-secret"} OMG_CLASSIFY_SINCE=${process.env.OMG_CLASSIFY_SINCE || "2026-12-09T00:00:00+09:00"} SYNC_POLL_MODE=fixture SYNC_POLL_ENABLED=false uv run --project backend uvicorn --app-dir backend app.main:app --host 127.0.0.1 --port ${backendPort}`,
      url: `${backendUrl}/health`,
      reuseExistingServer: false,
    },
    {
      command: `API_BASE_URL=${backendUrl} npm run dev -- --hostname 127.0.0.1 --port ${frontendPort}`,
      url: frontendUrl,
      reuseExistingServer: false,
    },
  ],
  use: { baseURL: frontendUrl, ...devices["Desktop Chrome"] },
});
