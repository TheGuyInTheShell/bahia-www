import { expect, test, type Locator, type Page } from "@playwright/test";

const ownerUsername = process.env.TEST_OWNER_USER!;
const ownerPassword = process.env.TEST_OWNER_PASS!;
const readerUsername = process.env.TEST_READER_USER!;
const readerPassword = process.env.TEST_READER_PASS!;

/** Datos sembrados por `setup_e2e.py`. */
const ACTIVE_WORKSPACE = "Taller de pruebas";
const ARCHIVED_WORKSPACE = "Archivo histórico";
const OWNER_ACTOR = "Arquitecto de pruebas";
const READER_ACTOR = "Lector de pruebas";
const ARCHIVE_ACTOR = "Archivista de pruebas";

const BAHIA_ROUTES = [
  "/bahia",
  "/bahia/workspaces",
  "/bahia/commands",
  "/bahia/users",
  "/bahia/files",
];

async function signIn(
  page: Page,
  username: string,
  password: string,
): Promise<void> {
  await page.goto("/sign/in");
  await page.locator("#input-username").fill(username);
  await page.locator("#input-password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/home\/?$/);
}

/** Tarjeta de estadística del resumen: la que lleva la etiqueta indicada. */
function statCard(page: Page, label: string): Locator {
  return page.locator("div.card").filter({
    has: page.locator("span.uppercase", { hasText: label }),
  });
}

/** Fila de tabla que contiene el texto indicado. */
function row(page: Page, text: string): Locator {
  return page.getByRole("row").filter({ hasText: text });
}

/** Bloque del resumen identificado por su encabezado. */
function section(page: Page, heading: string): Locator {
  return page.locator("section").filter({
    has: page.getByRole("heading", { name: heading, exact: true }),
  });
}

test.describe("app bahía", () => {
  test("the app is closed to anonymous visitors", async ({ page }) => {
    await page.goto("/bahia");

    await expect(page).toHaveURL(/\/sign\/in(?:\/|\?|$)/);
    await expect(
      page.getByRole("heading", { name: "Welcome Back" }),
    ).toBeVisible();
  });

  test("a role without the permission never reaches the app", async ({ page }) => {
    await signIn(page, readerUsername, readerPassword);

    // El selector de apps no ofrece la bahía a un rol sin el permiso.
    await expect(page.getByRole("link", { name: "Bahía" })).toHaveCount(0);

    // Y la ruta directa expulsa igual: el RBAC no depende del menú.
    await page.goto("/bahia");
    await expect(page).not.toHaveURL(/\/bahia/);
    await expect(page.getByRole("link", { name: "Bahía" })).toHaveCount(0);
  });

  test("the owner opens the app from the app selector", async ({ page }) => {
    await signIn(page, ownerUsername, ownerPassword);

    const app = page.getByRole("link", { name: "Bahía" });
    await expect(app).toBeVisible();
    await app.click();

    await expect(page).toHaveURL(/\/bahia\/?$/);
    await expect(
      page.getByRole("heading", { name: "Workspaces", exact: true }),
    ).toBeVisible();
  });

  test("the overview summarises workspaces, sessions, commands and documents", async ({
    page,
  }) => {
    await signIn(page, ownerUsername, ownerPassword);
    await page.goto("/bahia");

    await expect(statCard(page, "Workspaces").locator("span.text-2xl")).toHaveText(
      "2",
    );
    await expect(
      statCard(page, "Sesiones activas").locator("span.text-2xl"),
    ).toHaveText("3");
    await expect(
      statCard(page, "Usuarios con Actor").locator("span.text-2xl"),
    ).toHaveText("2");
    await expect(statCard(page, "Comandos").locator("span.text-2xl")).toHaveText(
      "5",
    );
    await expect(
      statCard(page, "Documentos").locator("span.text-2xl"),
    ).toHaveText("2");

    // El resumen muestra los tres bloques con los datos sembrados.
    await expect(
      section(page, "Workspaces").getByRole("row").filter({ hasText: ACTIVE_WORKSPACE }),
    ).toBeVisible();
    await expect(
      section(page, "Últimos comandos").getByRole("row").filter({ hasText: "resume" }),
    ).toBeVisible();
    await expect(
      section(page, "Sesiones abiertas")
        .getByRole("row")
        .filter({ hasText: OWNER_ACTOR }),
    ).toBeVisible();
  });

  test("the workspaces view counts members and sessions and hides the archived ones", async ({
    page,
  }) => {
    await signIn(page, ownerUsername, ownerPassword);
    await page.goto("/bahia/workspaces");

    const active = row(page, ACTIVE_WORKSPACE);
    await expect(active).toBeVisible();
    await expect(active.locator("td").nth(3)).toHaveText("2"); // miembros
    await expect(active.locator("td").nth(4)).toHaveText("2"); // sesiones
    await expect(active.locator("td").nth(5)).toHaveText("active");

    const archived = row(page, ARCHIVED_WORKSPACE);
    await expect(archived).toBeVisible();
    await expect(archived.locator("td").nth(3)).toHaveText("1");
    await expect(archived.locator("td").nth(5)).toHaveText("archived");

    await page.getByRole("link", { name: "Solo activos" }).click();

    await expect(page).toHaveURL(/archived=0/);
    await expect(row(page, ACTIVE_WORKSPACE)).toBeVisible();
    await expect(row(page, ARCHIVED_WORKSPACE)).toHaveCount(0);
  });

  test("the commands view logs the commands and filters them", async ({ page }) => {
    await signIn(page, ownerUsername, ownerPassword);
    await page.goto("/bahia/commands");

    await expect(row(page, "resume")).toBeVisible();
    await expect(row(page, "reunion")).toBeVisible();
    await expect(row(page, "borra")).toBeVisible();
    await expect(row(page, "planifica")).toBeVisible();
    await expect(page.getByText("Total: 5")).toBeVisible();

    await page.selectOption('select[name="command"]', "resume");
    await page.getByRole("button", { name: "Filtrar" }).click();

    await expect(page).toHaveURL(/command=resume/);
    await expect(row(page, "resume")).toHaveCount(1);
    await expect(row(page, "reunion")).toHaveCount(0);
    await expect(page.getByText("Total: 1")).toBeVisible();

    // El filtro anterior se limpia: el estado se comprueba solo.
    await page.selectOption('select[name="command"]', "");
    await page.selectOption('select[name="status"]', "rejected");
    await page.getByRole("button", { name: "Filtrar" }).click();

    await expect(page).toHaveURL(/status=rejected/);
    await expect(row(page, "borra")).toHaveCount(1);
    await expect(row(page, "resume")).toHaveCount(0);
    await expect(page.getByText("Total: 1")).toBeVisible();
  });

  test("the commands view logs metadata, not the conversation", async ({
    page,
  }) => {
    await signIn(page, ownerUsername, ownerPassword);
    await page.goto("/bahia/commands");

    // El log describe la acción y su resultado: no hay columna del mensaje.
    await expect(page.locator("thead th")).toHaveText([
      "Comando",
      "Origen",
      "Estado",
      "Usuario",
      "Workspace",
      "Idioma",
      "Cuándo",
    ]);

    // El argumento viaja como metadato del comando.
    await expect(row(page, "resume")).toContainText("el taller");
  });

  test("the users view shows one row per open session with its actor", async ({
    page,
  }) => {
    await signIn(page, ownerUsername, ownerPassword);
    await page.goto("/bahia/users");

    await expect(page.locator("tbody tr")).toHaveCount(3);
    await expect(row(page, OWNER_ACTOR)).toBeVisible();
    await expect(row(page, READER_ACTOR)).toBeVisible();
    await expect(row(page, ARCHIVE_ACTOR)).toBeVisible();
    await expect(page.getByText("Total: 3")).toBeVisible();

    // La sesión cerrada no es una sesión abierta: no aparece.
    await expect(page.locator("tbody tr")).toHaveCount(3);

    await page.selectOption('select[name="workspace_id"]', {
      label: ACTIVE_WORKSPACE,
    });
    await page.getByRole("button", { name: "Filtrar" }).click();

    await expect(page).toHaveURL(/workspace_id=\d+/);
    await expect(page.locator("tbody tr")).toHaveCount(2);
    await expect(row(page, OWNER_ACTOR)).toBeVisible();
    await expect(row(page, READER_ACTOR)).toBeVisible();
    await expect(row(page, ARCHIVE_ACTOR)).toHaveCount(0);
  });

  test("the files view explores the corpus and shows the revision history", async ({
    page,
  }) => {
    await signIn(page, ownerUsername, ownerPassword);
    await page.goto("/bahia/files");

    // Sin workspace, el ámbito es el corpus global de Knowledge.
    await expect(page.getByRole("link", { name: "reports/shared/knowledge.md" })).toBeVisible();

    await page.selectOption('select[name="workspace_id"]', {
      label: ACTIVE_WORKSPACE,
    });
    await page.getByRole("button", { name: "Abrir" }).click();

    await expect(page).toHaveURL(/workspace_id=\d+/);
    await expect(
      page.getByRole("link", { name: "reports/shared/plan.md" }),
    ).toBeVisible();
    await expect(
      page.getByRole("link", { name: "decisions/shared/arquitectura.md" }),
    ).toBeVisible();

    await page.getByRole("link", { name: "reports/shared/plan.md" }).click();

    await expect(page.locator("pre code")).toContainText("Plan de trabajo");
    await expect(page.locator("pre code")).toContainText("Revisión 3");

    const revisions = page
      .locator("section")
      .filter({ has: page.getByRole("heading", { name: "Revisiones" }) });
    await expect(revisions).toBeVisible();
    await expect(revisions.locator("li")).toHaveCount(3);
  });

  test("the app is read only: it offers no mutation controls", async ({ page }) => {
    await signIn(page, ownerUsername, ownerPassword);

    for (const route of BAHIA_ROUTES) {
      await page.goto(route);
      const forms = page.locator("form");
      const count = await forms.count();
      for (let index = 0; index < count; index += 1) {
        const method = (await forms.nth(index).getAttribute("method")) ?? "get";
        expect(method.toLowerCase()).toBe("get");
      }
    }
  });

  test("the views load without console errors or failed requests", async ({
    page,
  }) => {
    const problems: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") problems.push(`console: ${message.text()}`);
    });
    page.on("pageerror", (error) => problems.push(`pageerror: ${error.message}`));
    page.on("response", (response) => {
      if (response.status() >= 400) {
        problems.push(`http ${response.status()}: ${response.url()}`);
      }
    });

    await signIn(page, ownerUsername, ownerPassword);

    for (const route of BAHIA_ROUTES) {
      await page.goto(route);
      await expect(page.locator("main")).toBeVisible();
    }

    expect(problems).toEqual([]);
  });
});
