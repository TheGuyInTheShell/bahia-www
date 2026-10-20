import { defineConfig } from "@playwright/test";

const requiredEnvironment = [
  "DB_NAME",
  "DB_USER",
  "DB_PASSWORD",
  "DB_HOST",
  "DB_PORT",
  "TEST_OWNER_USER",
  "TEST_OWNER_PASS",
];

const missingEnvironment = requiredEnvironment.filter(
  (name) => !process.env[name]?.trim(),
);

if (missingEnvironment.length > 0) {
  throw new Error(
    `Missing E2E environment variables: ${missingEnvironment.join(", ")}`,
  );
}

const webServerEnvironment = Object.fromEntries(
  Object.entries(process.env).filter(([, value]) => value !== undefined),
) as Record<string, string>;
webServerEnvironment.MODE = "TEST";
webServerEnvironment.COOKIE_SECURE = "false";

export default defineConfig({
  testDir: "./src/tests/e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:8765",
    trace: "off",
    screenshot: "off",
    video: "off",
  },
  webServer: {
    command: "uv run uvicorn main:app --host 127.0.0.1 --port 8765",
    url: "http://127.0.0.1:8765/sign/in",
    timeout: 120_000,
    reuseExistingServer: false,
    env: webServerEnvironment,
  },
});
