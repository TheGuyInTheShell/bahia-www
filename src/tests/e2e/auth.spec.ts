import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

const ownerUsername = process.env.TEST_OWNER_USER!;
const ownerPassword = process.env.TEST_OWNER_PASS!;

async function signIn(page: Page, username: string, password: string) {
  await page.goto("/sign/in");
  await page.locator("#input-username").fill(username);
  await page.locator("#input-password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("anonymous users are redirected to sign in from /home", async ({ page }) => {
  await page.goto("/home");

  await expect(page).toHaveURL(/\/sign\/in(?:\/|\?|$)/);
  await expect(
    page.getByRole("heading", { name: "Welcome Back" }),
  ).toBeVisible();
});

test("invalid credentials show the sign-in error", async ({ page }) => {
  await signIn(page, `missing-${randomUUID()}`, "invalid-e2e-password");

  await expect(
    page.getByText("Incorrect username or password", { exact: true }),
  ).toBeVisible();
  await expect(page).toHaveURL(/\/sign\/in\/?$/);
});

test("the test owner can sign in and see permitted app links", async ({ page }) => {
  await signIn(page, ownerUsername, ownerPassword);

  await expect(page).toHaveURL(/\/home\/?$/);
  await expect(page.locator(".grid").getByRole("link").first()).toBeVisible();
});
