export {};

import { translate } from "../lib/i18n";

const m = (key: string, fallback: string, values: Record<string, string | number> = {}) =>
  translate(`scripts.pages.options.${key}`, fallback, values);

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
  commit_normalizer_mapping: Record<string, string>;
  embedding_model: string;
  embedding_version: string;
  embedding_dimensions: number;
};
type ProbeResponse = {
  status: "json" | "not_json" | "timeout" | "rate_limited" | "unavailable" | "error";
  model: string;
  routed_model: string;
  latency_ms: number;
  content: string;
  payload: unknown;
  message: string;
};

const form = document.querySelector<HTMLFormElement>("#openrouter-settings");
const status = document.querySelector<HTMLElement>("#openrouter-status");
const csrfToken = () => document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content ?? "";
const mappingInput = document.querySelector<HTMLInputElement>("#mapping-document");
const mappingStatus = document.querySelector<HTMLElement>("#mapping-document-status");
const mappingPreview = document.querySelector<HTMLElement>("#mapping-document-preview");
const mappingSaved = document.querySelector<HTMLElement>("#mapping-saved");
const saveMappingButton = document.querySelector<HTMLButtonElement>("#save-mapping");
const resetMappingButton = document.querySelector<HTMLButtonElement>("#reset-mapping");
const probeButton = document.querySelector<HTMLButtonElement>("#probe-model");
const probePanel = document.querySelector<HTMLElement>("#probe-panel");
const probeStatus = document.querySelector<HTMLElement>("#probe-status");
const probeMeta = document.querySelector<HTMLElement>("#probe-meta");
const probeJson = document.querySelector<HTMLElement>("#probe-json");
const probeText = document.querySelector<HTMLElement>("#probe-text");
const probeTextValue = document.querySelector<HTMLElement>("#probe-text-value");
const probeMessage = document.querySelector<HTMLElement>("#probe-message");

let savedMapping = "";
let lastPayload: unknown = null;
let lastProbeStatus: "json" | "not_json" | "other" | null = null;
let loadedSettings: OpenRouterSettings | null = null;

/**
 * Campos que el formulario debe enviar: solo los que difieren de lo cargado.
 *
 * Reenviar el formulario completo borra un modelo cuando la página se cargó
 * antes de que ese modelo se configurara: el selector vacío viaja como null y
 * el backend lo interpreta como un borrado explícito.
 */
function changedSettings(
  values: Record<string, FormDataEntryValue>,
  mappingPath: string,
  current: OpenRouterSettings,
): Partial<OpenRouterSettings> {
  const candidate: OpenRouterSettings = {
    base_url: String(values.base_url ?? ""),
    classifier_model: values.classifier_model ? String(values.classifier_model) : null,
    commit_normalizer_model: values.commit_normalizer_model
      ? String(values.commit_normalizer_model)
      : null,
    commit_normalizer_mapping: mappingPath ? { document: mappingPath } : {},
    embedding_model: String(values.embedding_model ?? ""),
    embedding_version: String(values.embedding_version ?? ""),
    embedding_dimensions: Number(values.embedding_dimensions),
  };
  const changed: Partial<OpenRouterSettings> = {};
  for (const key of Object.keys(candidate) as (keyof OpenRouterSettings)[]) {
    if (JSON.stringify(candidate[key]) !== JSON.stringify(current[key])) {
      (changed as Record<string, unknown>)[key] = candidate[key];
    }
  }
  return changed;
}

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

function setBadge(element: HTMLElement | null, tone: string, text: string) {
  if (!element) return;
  element.className = `options-status is-${tone}`;
  element.textContent = text;
}

function show(element: HTMLElement | null, visible: boolean) {
  element?.classList.toggle("hidden", !visible);
}

function resolvePath(payload: unknown, path: string): unknown {
  if (!path.trim()) return undefined;
  return path.split(".").reduce<unknown>((current, segment) => {
    if (current === null || current === undefined) return undefined;
    if (Array.isArray(current)) {
      if (!/^\d+$/.test(segment)) return undefined;
      return current[Number(segment)];
    }
    if (typeof current === "object" && segment in (current as Record<string, unknown>)) {
      return (current as Record<string, unknown>)[segment];
    }
    return undefined;
  }, payload);
}

function validateMapping(): boolean {
  if (!mappingInput) return false;
  const path = mappingInput.value.trim();
  const canValidate = lastPayload !== null;

  if (!canValidate) {
    if (mappingStatus) {
      mappingStatus.textContent = lastProbeStatus === "not_json"
        ? m("no_json", "Sin respuesta JSON")
        : m("mapping_hint", "Prueba el modelo para validar la ruta");
      mappingStatus.className = lastProbeStatus === "not_json"
        ? "text-xs font-medium text-error"
        : "text-xs font-medium text-base-content/60";
    }
    if (mappingPreview) {
      mappingPreview.textContent = "—";
      mappingPreview.title = "";
    }
    if (saveMappingButton) saveMappingButton.disabled = true;
    show(mappingSaved, false);
    return false;
  }

  const resolved = resolvePath(lastPayload, path);
  const valid = typeof resolved === "string" && resolved.trim().length > 0;
  const unchanged = path === savedMapping;

  if (mappingStatus) {
    mappingStatus.textContent = valid
      ? m("mapping_valid", "Resuelve a string")
      : m("mapping_invalid", "No resuelve a string");
    mappingStatus.className = valid
      ? "text-xs font-medium text-success"
      : "text-xs font-medium text-error";
  }
  if (mappingPreview) {
    mappingPreview.textContent = valid
      ? String(resolved).replace(/\s+/g, " ").trim()
      : m("mapping_missing", "La ruta no existe o no devuelve texto.");
    mappingPreview.title = valid ? String(resolved) : "";
  }
  if (saveMappingButton) saveMappingButton.disabled = !valid || unchanged;
  show(mappingSaved, valid && unchanged);
  return valid;
}

function renderProbe(data: ProbeResponse) {
  show(probePanel, true);
  show(probeJson, false);
  show(probeText, false);
  show(probeMessage, false);
  if (probeMeta) {
    const routed = data.routed_model || data.model;
    probeMeta.textContent = routed ? `${routed} · ${data.latency_ms} ms` : "";
  }

  if (data.status === "json") {
    lastProbeStatus = "json";
    setBadge(probeStatus, "ok", m("json_valid", "JSON válido"));
    lastPayload = data.payload;
    if (probeJson) probeJson.textContent = JSON.stringify(data.payload, null, 2);
    show(probeJson, true);
    if (mappingInput) {
      mappingInput.disabled = false;
      if (!savedMapping && !mappingInput.value.trim()) {
        const document = resolvePath(data.payload, "document");
        if (typeof document === "string") mappingInput.value = "document";
      }
    }
    validateMapping();
    return;
  }

  lastPayload = null;
  if (mappingInput) mappingInput.disabled = true;

  if (data.status === "not_json") {
    lastProbeStatus = "not_json";
    setBadge(probeStatus, "bad", m("not_json", "No es JSON"));
    if (probeTextValue) probeTextValue.textContent = data.content || "(respuesta vacía)";
    show(probeText, true);
  } else {
    lastProbeStatus = "other";
    setBadge(probeStatus, "warning", m("no_response", "Sin respuesta"));
    if (probeMessage) {
      probeMessage.textContent = data.message || m("probe_failed", "No se pudo obtener una respuesta del modelo.");
      show(probeMessage, true);
    }
  }
  validateMapping();
}

async function probeModel() {
  const select = document.querySelector<HTMLSelectElement>("#commit-model");
  const model = select?.value ?? "";
  if (!model) {
    if (status) status.textContent = m("select_model", "Selecciona un modelo antes de probarlo.");
    return;
  }
  if (probeButton) probeButton.disabled = true;
  show(probePanel, true);
  show(probeJson, false);
  show(probeText, false);
  show(probeMessage, false);
  setBadge(probeStatus, "info", m("probe_loading", "Consultando modelo"));
  if (probeMeta) probeMeta.textContent = "";
  if (status) status.textContent = "";

  try {
    const result = await request<ProbeResponse>("/api/v1/options/ai/openrouter/probe", {
      method: "POST",
      body: JSON.stringify({ model }),
    });
    renderProbe(result);
  } catch {
    lastPayload = null;
    lastProbeStatus = "other";
    setBadge(probeStatus, "bad", m("error", "Error"));
    if (probeMessage) {
      probeMessage.textContent = m("probe_error", "No se pudo probar el modelo. Intenta de nuevo.");
      show(probeMessage, true);
    }
    validateMapping();
  } finally {
    if (probeButton) probeButton.disabled = false;
  }
}

async function saveMapping() {
  if (!mappingInput) return;
  if (!validateMapping()) return;
  const path = mappingInput.value.trim();
  if (saveMappingButton) saveMappingButton.disabled = true;
  try {
    loadedSettings = await request<OpenRouterSettings>("/api/v1/options/ai/openrouter", {
      method: "PUT",
      body: JSON.stringify({ commit_normalizer_mapping: { document: path } }),
    });
    savedMapping = path;
    validateMapping();
    if (status) status.textContent = m("mapping_saved", "Mapeo guardado.");
  } catch {
    if (status) status.textContent = m("mapping_save_error", "No se pudo guardar el mapeo.");
    if (saveMappingButton) saveMappingButton.disabled = false;
  }
}

async function loadSettings() {
  const settings = await request<OpenRouterSettings>("/api/v1/options/ai/openrouter");
  loadedSettings = settings;
  const fields = Object.entries(settings) as [keyof OpenRouterSettings, OpenRouterSettings[keyof OpenRouterSettings]][];
  for (const [name, value] of fields) {
    const input = form?.elements.namedItem(name);
    if (input instanceof HTMLInputElement) input.value = value === null ? "" : String(value);
  }
  savedMapping = settings.commit_normalizer_mapping?.document ?? "";
  if (mappingInput) mappingInput.value = savedMapping;
  show(mappingSaved, Boolean(savedMapping));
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
  if (input === null || output === null) return m("price_unavailable", "precio no disponible");
  if (input === 0 && output === 0) return m("price_free", "Gratis");
  const amount = (value: number) => `$${value < 0.01 ? value.toFixed(4) : value.toFixed(2)}`;
  return m("price_format", "{input} entrada · {output} salida por 1M tokens", {
    input: amount(input),
    output: amount(output),
  });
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
    saved.textContent = m("saved_selection", "{id} (selección guardada)", { id: selected });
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
  empty.textContent = capability === "classifier"
    ? m("no_model_selected", "Sin modelo seleccionado")
    : m("select_model_option", "Selecciona un modelo");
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
    saved.textContent = m("saved_selection", "{id} (selección guardada)", { id: selected });
    saved.selected = true;
    select.append(saved);
  }
}

form?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector<HTMLButtonElement>('button[type="submit"]');
  if (button) button.disabled = true;
  if (status) status.textContent = "";

  const mappingPath = mappingInput?.value.trim() ?? "";
  if (mappingPath && mappingPath !== savedMapping && !validateMapping()) {
    if (status) status.textContent = m("mapping_invalid_submit", "La ruta del mapeo no resuelve a un texto en la respuesta probada.");
    if (button) button.disabled = false;
    return;
  }

  if (!loadedSettings) {
    if (status) status.textContent = m("options_not_loaded", "Carga las opciones antes de guardar.");
    if (button) button.disabled = false;
    return;
  }

  const values = Object.fromEntries(new FormData(form).entries());
  const settings = changedSettings(values, mappingPath, loadedSettings);
  if (Object.keys(settings).length === 0) {
    if (status) status.textContent = m("options_unchanged", "No hay cambios que guardar.");
    if (button) button.disabled = false;
    return;
  }

  try {
    loadedSettings = await request<OpenRouterSettings>("/api/v1/options/ai/openrouter", {
      method: "PUT",
      body: JSON.stringify(settings),
    });
    savedMapping = mappingPath;
    show(mappingSaved, Boolean(savedMapping));
    if (status) status.textContent = m("options_saved", "Opciones guardadas.");
  } catch {
    if (status) status.textContent = m("options_save_error", "No se pudieron guardar las opciones. La selección actual se conserva.");
  } finally {
    if (button) button.disabled = false;
  }
});

mappingInput?.addEventListener("input", validateMapping);

saveMappingButton?.addEventListener("click", () => {
  void saveMapping();
});

resetMappingButton?.addEventListener("click", () => {
  if (!mappingInput) return;
  mappingInput.value = savedMapping;
  validateMapping();
  show(mappingSaved, Boolean(savedMapping));
});

probeButton?.addEventListener("click", () => {
  void probeModel();
});

document.querySelector<HTMLSelectElement>("#commit-model")?.addEventListener("change", () => {
  lastPayload = null;
  lastProbeStatus = null;
  show(probePanel, false);
  if (mappingInput) mappingInput.disabled = false;
  validateMapping();
});

for (const [capability, query, select] of [
  ["classifier", "#classifier-query", "#classifier-model"],
  ["commit-normalizer", "#commit-query", "#commit-model"],
  ["embedding", "#embedding-query", "#embedding-model"],
] as const) {
  document.querySelector<HTMLInputElement>(query)?.addEventListener("input", () => {
    const selected = document.querySelector<HTMLSelectElement>(select)?.value ?? "";
    void loadModels(capability, query, select, selected).catch(() => {
      if (status) status.textContent = m("catalog_error", "No se pudo consultar el catálogo. La selección guardada no ha cambiado.");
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
    if (status) status.textContent = m("catalog_updated", "Catálogo actualizado.");
  } catch {
    if (status) status.textContent = m("catalog_update_error", "No se pudo actualizar el catálogo. Las opciones guardadas se conservan.");
  }
});

document.querySelector<HTMLInputElement>("#decision-query")?.addEventListener("input", () => {
  void loadModels("jev-decision", "#decision-query", "#decision-models", null).catch(() => {
    if (status) status.textContent = m("decision_catalog_error", "No se pudo consultar el catálogo de modelos de decisiones.");
  });
});

void loadSettings().catch(() => {
  if (status) status.textContent = m("load_error", "No se pudieron cargar las opciones. Intenta actualizar el catálogo o vuelve a cargar la página.");
});
