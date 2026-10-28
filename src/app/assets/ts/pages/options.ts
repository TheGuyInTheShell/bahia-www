export {};

type Capability = "classifier" | "embedding" | "jev-decision" | "commit-normalizer";
type CatalogItem = {
  id: string;
  name: string;
  provider: string | null;
  input_modalities: string[];
  output_modalities: string[];
  supported_parameters: string[];
  compatible: boolean;
  input_price_per_million: number | null;
  output_price_per_million: number | null;
};
type OpenRouterSettings = {
  base_url: string;
  classifier_model: string | null;
  commit_normalizer_model: string | null;
  embedding_model: string;
  embedding_version: string;
  embedding_dimensions: number;
};

const form = document.querySelector<HTMLFormElement>("#openrouter-settings");
const status = document.querySelector<HTMLElement>("#openrouter-status");
const csrfToken = () => document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content ?? "";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    credentials: "same-origin",
    ...init,
    headers: {
      ...(init?.headers ?? {}),
      ...(init?.method && init.method !== "GET" ? { "X-CSRF-Token": csrfToken() } : {}),
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json() as Promise<T>;
}

async function loadSettings() {
  const settings = await request<OpenRouterSettings>("/api/v1/options/ai/openrouter");
  const fields = Object.entries(settings) as [keyof OpenRouterSettings, OpenRouterSettings[keyof OpenRouterSettings]][];
  for (const [name, value] of fields) {
    const input = form?.elements.namedItem(name);
    if (input instanceof HTMLInputElement) input.value = value === null ? "" : String(value);
  }
  await Promise.all([
    loadModels("classifier", "#classifier-query", "#classifier-model", settings.classifier_model),
    loadModels("commit-normalizer", "#commit-query", "#commit-model", settings.commit_normalizer_model),
    loadModels("embedding", "#embedding-query", "#embedding-model", settings.embedding_model),
    loadModels("jev-decision", "#decision-query", "#decision-models", null),
  ]);
}

function priceLabel(model: CatalogItem): string {
  const input = model.input_price_per_million;
  const output = model.output_price_per_million;
  if (input === null || output === null) return "precio no disponible";
  if (input === 0 && output === 0) return "Gratis";
  const amount = (value: number) => `$${value < 0.01 ? value.toFixed(4) : value.toFixed(2)}`;
  return `${amount(input)} entrada · ${amount(output)} salida por 1M tokens`;
}

async function loadModels(
  capability: Capability,
  querySelector: string,
  selectSelector: string,
  selected: string | null,
  refresh = false,
) {
  const query = document.querySelector<HTMLInputElement>(querySelector)?.value ?? "";
  const select = document.querySelector<HTMLSelectElement>(selectSelector);
  const list = capability === "jev-decision"
    ? document.querySelector<HTMLUListElement>(selectSelector)
    : null;
  if (capability === "jev-decision" ? !list : !select) return;
  if (selected && select) {
    const saved = document.createElement("option");
    saved.value = selected;
    saved.textContent = `${selected} (selección guardada)`;
    saved.selected = true;
    select.replaceChildren(saved);
  }
  const url = new URL("/api/v1/options/ai/models", window.location.origin);
  url.searchParams.set("capability", capability);
  url.searchParams.set("q", query);
  const result = await request<{ data: CatalogItem[] }>(
    refresh ? "/api/v1/options/ai/models/refresh?" + url.searchParams.toString() : url.toString(),
    refresh ? { method: "POST" } : undefined,
  );
  if (capability === "jev-decision" && list) {
    list.replaceChildren();
    for (const model of result.data) {
      const item = document.createElement("li");
      item.textContent = `${model.name} — ${model.id} · ${model.input_modalities.join("+")} → ${model.output_modalities.join("+")} · ${model.provider ?? ""} · parameters: ${model.supported_parameters.join(", ") || "none"}`;
      list.append(item);
    }
    return;
  }
  if (!select) return;
  const empty = document.createElement("option");
  empty.value = "";
  empty.textContent = capability === "classifier" ? "Sin modelo seleccionado" : "Selecciona un modelo";
  select.replaceChildren(empty);
  for (const model of result.data) {
    const option = document.createElement("option");
    option.value = model.id;
    option.textContent = `${model.name} — ${model.id} · ${priceLabel(model)}`;
    option.selected = model.id === selected;
    select.append(option);
  }
  if (selected && !result.data.some((model) => model.id === selected)) {
    const saved = document.createElement("option");
    saved.value = selected;
    saved.textContent = `${selected} (selección guardada)`;
    saved.selected = true;
    select.append(saved);
  }
}

form?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector<HTMLButtonElement>('button[type="submit"]');
  if (button) button.disabled = true;
  if (status) status.textContent = "";
  try {
    const values = Object.fromEntries(new FormData(form).entries());
    const settings = {
      ...values,
      classifier_model: values.classifier_model || null,
      commit_normalizer_model: values.commit_normalizer_model || null,
      embedding_dimensions: Number(values.embedding_dimensions),
    };
    await request<OpenRouterSettings>("/api/v1/options/ai/openrouter", {
      method: "PUT",
      body: JSON.stringify(settings),
    });
    if (status) status.textContent = "Opciones guardadas.";
  } catch {
    if (status) status.textContent = "No se pudieron guardar las opciones. La selección actual se conserva.";
  } finally {
    if (button) button.disabled = false;
  }
});

for (const [capability, query, select] of [
  ["classifier", "#classifier-query", "#classifier-model"],
  ["commit-normalizer", "#commit-query", "#commit-model"],
  ["embedding", "#embedding-query", "#embedding-model"],
] as const) {
  document.querySelector<HTMLInputElement>(query)?.addEventListener("input", () => {
    const selected = document.querySelector<HTMLSelectElement>(select)?.value ?? "";
    void loadModels(capability, query, select, selected).catch(() => {
      if (status) status.textContent = "No se pudo consultar el catálogo. La selección guardada no ha cambiado.";
    });
  });
}

document.querySelector<HTMLButtonElement>("#refresh-models")?.addEventListener("click", async () => {
  try {
    await Promise.all([
      loadModels("classifier", "#classifier-query", "#classifier-model", document.querySelector<HTMLSelectElement>("#classifier-model")?.value ?? "", true),
      loadModels("commit-normalizer", "#commit-query", "#commit-model", document.querySelector<HTMLSelectElement>("#commit-model")?.value ?? "", true),
      loadModels("embedding", "#embedding-query", "#embedding-model", document.querySelector<HTMLSelectElement>("#embedding-model")?.value ?? "", true),
      loadModels("jev-decision", "#decision-query", "#decision-models", null, true),
    ]);
    if (status) status.textContent = "Catálogo actualizado.";
  } catch {
    if (status) status.textContent = "No se pudo actualizar el catálogo. Las opciones guardadas se conservan.";
  }
});

document.querySelector<HTMLInputElement>("#decision-query")?.addEventListener("input", () => {
  void loadModels("jev-decision", "#decision-query", "#decision-models", null).catch(() => {
    if (status) status.textContent = "No se pudo consultar el catálogo de modelos de decisiones.";
  });
});

void loadSettings().catch(() => {
  if (status) status.textContent = "No se pudieron cargar las opciones. Intenta actualizar el catálogo o vuelve a cargar la página.";
});
