import path from "node:path";
import { defineConfig } from "@playwright/test";

const python = path.resolve(__dirname, "../backend/.venv/Scripts/python.exe");
// The proxy target is fixed when Next.js builds, so these tests have their own build folder.
const env = { IG_API_URL: "http://127.0.0.1:8100", IG_DIST_DIR: ".next-e2e", NEXT_TELEMETRY_DISABLED: "1" };

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  workers: 3,
  timeout: 30_000,
  reporter: "list",
  use: {
    baseURL: "http://localhost:3100",
    channel: "msedge", // Already part of Windows, so nothing is downloaded.
    screenshot: "only-on-failure",
  },
  webServer: [
    { command: `"${python}" e2e/server.py`, url: "http://127.0.0.1:8100/health/ready", timeout: 60_000 },
    { command: "npm run build && npm run start -- -p 3100", url: "http://localhost:3100/login", timeout: 180_000, env },
  ],
});
