import { existsSync } from "node:fs";
import path from "node:path";
import { defineConfig } from "@playwright/test";

const configDir = typeof __dirname !== "undefined" ? __dirname : process.cwd();

// El entorno E2E es aislado del de desarrollo: bases propias, corpus Git
// propio y RBAC real. Sus variables se cargan aquí para que la suite se
// pueda lanzar tanto con `npm run test:e2e` como con `npx playwright test`.
const envFile = path.join(configDir, ".env.e2e");
if (existsSync(envFile)) {
  process.loadEnvFile(envFile);
}

const requiredEnvironment = [
  "DB_NAME",
  "DB_USER",
  "DB_PASSWORD",
  "DB_HOST",
  "DB_PORT",
  "TEST_OWNER_USER",
  "TEST_OWNER_PASS",
  "TEST_READER_USER",
  "TEST_READER_PASS",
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
// La salida del proceso es una tuberia: sin UTF-8 los plugins que imprimen
// simbolos se saltan al inicializar.
webServerEnvironment.PYTHONIOENCODING = "utf-8";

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
    // El preparo va delante del servidor: las tres bases, el corpus Git y
    // los datos sembrados existen antes de que la app los lea.
    command:
      "uv run python src/tests/e2e/setup_e2e.py && " +
      "uv run uvicorn main:app --host 127.0.0.1 --port 8765",
    url: "http://127.0.0.1:8765/sign/in",
    timeout: 120_000,
    reuseExistingServer: false,
    env: webServerEnvironment,
  },
});
