import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./src/tests/e2e",
  testMatch: "inventory-elements-ui.spec.ts",
  workers: 1,
  reporter: "list",
  use: { browserName: "chromium", headless: true },
});
