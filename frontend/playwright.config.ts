import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://127.0.0.1:18765",
    channel: "chrome",
    trace: "retain-on-failure",
  },
  webServer: process.env.E2E_SKIP_SERVER
    ? undefined
    : {
        command:
          '.\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18765',
        cwd: "..",
        url: "http://127.0.0.1:18765/api/health",
        reuseExistingServer: true,
      },
});
