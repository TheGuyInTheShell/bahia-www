import { expect, test, type Page } from "@playwright/test";

const ownerUsername = process.env.TEST_OWNER_USER!;
const ownerPassword = process.env.TEST_OWNER_PASS!;

const settings = {
  base_url: "https://openrouter.ai/api/v1",
  classifier_model: "vendor/classifier",
  commit_normalizer_model: "vendor/normalizer",
  commit_normalizer_mapping: { document: "document" },
  embedding_model: "vendor/embedding",
  embedding_version: "1",
  embedding_dimensions: 1024,
};

function catalog(id: string) {
  return {
    id,
    name: id,
    provider: "vendor",
    input_modalities: ["text"],
    output_modalities: ["text"],
    supported_parameters: ["response_format"],
    compatible: true,
    input_price_per_million: 0,
    output_price_per_million: 0,
  };
}

async function signIn(page: Page) {
  await page.goto("/sign/in");
  await page.locator("#input-username").fill(ownerUsername);
  await page.locator("#input-password").fill(ownerPassword);
  await page.getByRole("button", { name: /Sign in|Iniciar sesión/ }).click();
  await expect(page).toHaveURL(/\/home\/?$/);
}

async function routeCatalogs(page: Page) {
  await page.route("**/api/v1/options/ai/models*", async (route) => {
    const url = new URL(route.request().url());
    const capability = url.searchParams.get("capability") ?? "";
    const data =
      capability === "classifier"
        ? [catalog("vendor/classifier"), catalog("vendor/other-classifier")]
        : capability === "commit-normalizer"
          ? [catalog("vendor/normalizer")]
          : capability === "embedding"
            ? [catalog("vendor/embedding")]
            : [];
    await route.fulfill({ json: { data } });
  });
}

async function routeSettings(page: Page, updates: Array<Record<string, unknown>> = []) {
  await page.route("**/api/v1/options/ai/openrouter", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({ json: settings });
      return;
    }
    const payload = (route.request().postDataJSON() ?? {}) as Record<string, unknown>;
    updates.push(payload);
    const response = { ...settings, ...payload };
    if (payload.clear_classifier_model === true) {
      response.classifier_model = null;
      delete response.clear_classifier_model;
    }
    await route.fulfill({ json: response });
  });
}

test("options renders the saved models and never deletes the classifier implicitly", async ({
  page,
}) => {
  await signIn(page);
  const updates: Array<Record<string, unknown>> = [];
  await routeCatalogs(page);
  await routeSettings(page, updates);

  await page.goto("/options");

  // Alpine hidrata el formulario desde el catálogo y conserva la selección.
  await expect(page.locator("#classifier-model")).toHaveValue("vendor/classifier");
  await expect(page.locator("#commit-model")).toHaveValue("vendor/normalizer");
  await expect(page.locator("#embedding-model")).toHaveValue("vendor/embedding");

  // Un cambio que no toca los modelos no reenvía los selectores.
  await page.locator("summary", { hasText: /Embeddings/ }).click();
  await page.locator('input[name="embedding_version"]').fill("2");
  await page.getByRole("button", { name: /Guardar opciones|Save options/ }).click();
  await expect(page.getByRole("status")).toContainText(/Opciones guardadas|Options saved/);

  expect(updates).toHaveLength(1);
  expect(updates[0]).toEqual({ embedding_version: "2" });
  await expect(page.locator("#classifier-model")).toHaveValue("vendor/classifier");

  // Cambiar el clasificador sí lo escribe y el catálogo conserva el elegido.
  await page.locator("summary", { hasText: /Clasificador|Classifier/ }).click();
  await page.locator("#classifier-model").selectOption("vendor/other-classifier");
  await page.getByRole("button", { name: /Guardar opciones|Save options/ }).click();
  await expect(page.getByRole("status")).toContainText(/Opciones guardadas|Options saved/);

  expect(updates).toHaveLength(2);
  expect(updates[1]).toEqual({ classifier_model: "vendor/other-classifier" });
  await expect(page.locator("#classifier-model")).toHaveValue("vendor/other-classifier");

  // Borrar el clasificador es una acción explícita, no un null implícito.
  await page.locator("#classifier-model").selectOption("");
  await page.getByRole("button", { name: /Guardar opciones|Save options/ }).click();
  await expect(page.getByRole("status")).toContainText(/Opciones guardadas|Options saved/);
  expect(updates[2]).toEqual({ clear_classifier_model: true });
  await expect(page.locator("#classifier-model")).toHaveValue("");
});

test("options shows the probed JSON and validates the mapping reactively", async ({ page }) => {
  await signIn(page);
  await routeCatalogs(page);
  await routeSettings(page);
  await page.route("**/api/v1/options/ai/openrouter/probe", async (route) => {
    await route.fulfill({
      json: {
        status: "json",
        model: "vendor/normalizer",
        routed_model: "vendor/routed",
        latency_ms: 42,
        content: '{"document":"texto"}',
        payload: { document: "texto" },
        message: "",
      },
    });
  });

  await page.goto("/options");
  await expect(page.locator("#probe-panel")).toBeHidden();

  await page.locator("#probe-model").click();
  await expect(page.locator("#probe-panel")).toBeVisible();
  await expect(page.locator("#probe-json")).toContainText("texto");
  await expect(page.locator("#probe-meta")).toContainText("vendor/routed · 42 ms");

  await page.locator("#mapping-document").fill("nope");
  await expect(page.locator("#mapping-document-status")).toHaveText(
    /No resuelve a string|Does not resolve to a string/,
  );
  await expect(page.locator("#save-mapping")).toBeDisabled();

  await page.locator("#mapping-document").fill("document");
  await expect(page.locator("#mapping-document-status")).toHaveText(
    /Resuelve a string|Resolves to a string/,
  );
});
