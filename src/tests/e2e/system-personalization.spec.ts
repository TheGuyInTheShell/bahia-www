import { expect, test, type Page } from "@playwright/test";

const ownerUsername = process.env.TEST_OWNER_USER!;
const ownerPassword = process.env.TEST_OWNER_PASS!;

async function signIn(page: Page) {
  await page.goto("/sign/in");
  await page.locator("#input-username").fill(ownerUsername);
  await page.locator("#input-password").fill(ownerPassword);
  await page.getByRole("button", { name: /Sign in|Iniciar sesión/ }).click();
  await expect(page).toHaveURL(/\/home\/?$/);
}

test("admin can save global appearance, then restore defaults", async ({ page }) => {
  await signIn(page);
  await page.goto("/options/personalization");
  const accountMenu = page.locator('nav button[aria-haspopup="true"]');
  if (await accountMenu.getAttribute("aria-expanded") === "true") {
    await accountMenu.click();
  }

  await expect(page.getByRole("heading", { name: "Personalización del sistema" })).toBeVisible();
  await page.locator("#theme").selectOption("dark");
  await page.locator("#save-personalization").evaluate((button: HTMLButtonElement) => button.click());
  await expect(page.getByRole("status")).toContainText("Configuración guardada");

  await page.goto("/home");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

  await page.goto("/options/personalization");
  await page.getByRole("button", { name: "Restaurar valores predeterminados" }).click();
  await expect(page.getByRole("status")).toContainText("Valores predeterminados restaurados");
});

test("personalization interface is translated using the active i18n language", async ({ page }) => {
  await signIn(page);
  await page.context().addCookies([{ name: "language", value: "en", url: "http://127.0.0.1:8765" }]);
  expect((await page.context().cookies("http://127.0.0.1:8765")).find((cookie) => cookie.name === "language")?.value).toBe("en");
  await page.goto("/options/personalization");

  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(page.getByRole("heading", { name: "System personalization" })).toBeVisible();
});
