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

async function fillManifestForm(page: Page) {
  const values: Record<string, string> = {
    manifest_id: "gemini-web", version: "1.0.0", schema_version: "1", client: "gemini-web",
    domains: "gemini.google.com", "extension_compatibility.min": "0.1.0",
    "extension_compatibility.max_exclusive": "1.0.0", "selectors.message_container": "x",
    "selectors.message_body": "x", "selectors.message_role": "x", "selectors.composer": "x",
    "role_values.user": "user", "role_values.assistant": "assistant",
    issued_at: "2026-10-26T00:00",
  };
  for (const [name, value] of Object.entries(values)) {
    await page.locator(`[name="${name}"]`).fill(value);
  }
}

test("saving a draft shows progress and adds it to the list without reloading", async ({ page }) => {
  await signIn(page);
  await page.route("**/api/v1/platforms/", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ json: { items: [] } });
    const payload = route.request().postDataJSON();
    expect(payload.selectors.send_control).toBe('#xap-skip-link-target > div > chat-window > div.xap-uploader-dropzone.chat-container.ng-trigger.ng-trigger-chatHistoryImmersiveTransitions > input-container > div > input-area-v2 > div > fieldset > div > div.trailing-actions-wrapper.ng-tns-c3751541948-4 > div > div.mat-mdc-tooltip-trigger.send-button-container.visible.persistent-mic.ng-tns-c3751541948-4.inner.is-mobile-device.lm-enabled.ng-trigger.ng-trigger-sendButtonVisibility.ng-star-inserted > gem-icon-button > button ');
    expect(payload.submit_mode).toBe("click_control");
    await new Promise((resolve) => setTimeout(resolve, 150));
    await route.fulfill({ json: {
      manifest_id: "gemini-web", version: "1.0.0", status: "draft", enabled: false,
    } });
  });
  await page.goto("/platforms");

  const url = page.url();
  await fillManifestForm(page);
  const save = page.locator('#platform-manifest-form button[type="submit"]');
  await save.click();
  await expect(save).toBeDisabled();
  await expect(page.locator("#platform-manifest-status")).toContainText("Draft saved");
  await expect(page.locator("#platform-manifests tbody tr").first().locator("td").nth(0)).toHaveText("gemini-web");
  await expect(page.locator("#platform-manifests tbody tr").first().locator("td").nth(2)).toHaveText("draft");
  expect(page.url()).toBe(url);
});

test("publishing updates the row in place and reports completion", async ({ page }) => {
  await signIn(page);
  await page.route("**/api/v1/platforms/", async (route) => {
    if (route.request().method() !== "POST") return route.fulfill({ json: { items: [] } });
    await route.fulfill({ json: {
      manifest_id: "gemini-web", version: "1.0.0", status: "draft", enabled: false,
    } });
  });
  await page.route("**/api/v1/platforms/gemini-web/1.0.0/publish", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 150));
    await route.fulfill({ json: {
      manifest_id: "gemini-web", version: "1.0.0", status: "published", enabled: true,
    } });
  });
  await page.goto("/platforms");

  const url = page.url();
  await fillManifestForm(page);
  await page.locator('#platform-manifest-form button[type="submit"]').click();
  const publish = page.locator('[data-publish="gemini-web"]');
  await publish.click();
  await expect(publish).toBeDisabled();
  await expect(page.locator("#platform-manifest-status")).toContainText("Manifest published");
  await expect(page.locator("#platform-manifests tbody tr").first().locator("td").nth(2)).toHaveText("published");
  await expect(page.locator("#platform-manifests tbody tr").first().locator("td").nth(3)).toHaveText("Yes");
  await expect(page.locator('[data-publish="gemini-web"]')).toHaveCount(0);
  expect(page.url()).toBe(url);
});

test("editing a published manifest snapshots the prior version and publishes the new form values", async ({ page }) => {
  await signIn(page);
  await page.goto("/platforms");
  await page.evaluate(() => {
    const body = document.querySelector("#platform-manifests-body");
    if (!body) throw new Error("Manifest table is unavailable");
    document.querySelector<HTMLElement>("#platform-manifests-container")?.classList.remove("hidden");
    const table = document.querySelector<HTMLElement>("#platform-manifests-container");
    if (table) table.hidden = false;
    const empty = document.querySelector<HTMLElement>("#platform-manifests-empty");
    if (empty) empty.hidden = true;
    const row = document.createElement("tr");
    row.dataset.manifest = JSON.stringify({
      manifest_id: "gemini-web", schema_version: 1, version: "1.0.0", client: "gemini-web",
      domains: ["gemini.google.com"],
      extension_compatibility: { min: "0.1.0", max_exclusive: "1.0.0" },
      selectors: { message_container: "user-query", message_body: ".markdown-main-panel",
        message_role: ".role", composer: "rich-textarea [contenteditable=\"true\"]" },
      role_values: { user: ["user"], assistant: ["Gemini said"] },
      composer_kind: "contenteditable", submit_mode: "disabled", issued_at: "2026-10-26T00:00:00Z",
    });
    row.innerHTML = '<td>gemini-web</td><td>1.0.0</td><td>published</td><td>Yes</td><td><button data-edit="gemini-web" data-version="1.0.0">Edit</button></td>';
    body.append(row);
  });
  await page.route("**/api/v1/platforms/gemini-web/1.0.0", async (route) => {
    expect(route.request().method()).toBe("PUT");
    const payload = route.request().postDataJSON();
    expect(payload.version).toBe("1.0.1");
    expect(payload.selectors.composer).toBe('rich-textarea [contenteditable="true"]');
    await route.fulfill({ json: {
      manifest_id: "gemini-web", version: "1.0.1", status: "published", enabled: true,
      manifest: payload,
    } });
  });

  const url = page.url();
  await page.locator('[data-edit="gemini-web"]').click();
  await expect(page.locator("#platform-manifest-form")).toHaveAttribute("data-mode", "edit");
  await expect(page.locator('[name="manifest_id"]')).toHaveValue("gemini-web");
  await page.locator('[name="version"]').fill("1.0.1");
  await page.locator('[name="selectors.composer"]').fill('rich-textarea [contenteditable="true"]');
  await page.locator('#platform-manifest-form button[type="submit"]').click();

  await expect(page.locator("#platform-manifest-status")).toContainText("published");
  await expect(page.locator("#platform-manifests-body tr").first().locator("td").nth(2)).toHaveText("snapshot");
  await expect(page.locator("#platform-manifests-body tr").last().locator("td").nth(1)).toHaveText("1.0.1");
  await expect(page.locator("#platform-manifests-body tr").last().locator("td").nth(2)).toHaveText("published");
  await expect(page.locator("#platform-manifests-body tr").first().locator("[data-edit], [data-publish]")).toHaveCount(0);
  await expect(page.locator("#platform-manifests-body tr").first().getByText("View snapshot")).toBeVisible();
  expect(page.url()).toBe(url);
});
