export type Capability = "classifier" | "embedding" | "jev-decision" | "commit-normalizer";

export type OpenRouterSettings = {
  base_url: string;
  classifier_model: string | null;
  commit_normalizer_model: string | null;
  commit_normalizer_mapping: Record<string, string>;
  embedding_model: string;
  embedding_version: string;
  embedding_dimensions: number;
};

export type OpenRouterSettingsUpdate = Partial<OpenRouterSettings> & {
  clear_classifier_model?: true;
};

export type CatalogItem = {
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

export type ProbeResponse = {
  status: "json" | "not_json" | "timeout" | "rate_limited" | "unavailable" | "error";
  model: string;
  routed_model: string;
  latency_ms: number;
  content: string;
  payload: unknown;
  message: string;
};

/** Campos que el formulario escribe solo después de un cambio explícito. */
export type ModelField = "classifier_model" | "commit_normalizer_model" | "embedding_model";

/** Opción de un selector de modelos: la guardada puede no estar en el catálogo. */
export type CatalogOption = { id: string; model: CatalogItem | null };

/**
 * Campos que el formulario debe enviar: solo los que difieren de lo cargado.
 *
 * Un campo de modelo nunca se deduce de un selector vacío. El selector puede
 * estar vacío porque el catálogo aún no cargó o porque una respuesta vieja
 * llegó después de elegir: enviar `null` ahí borraría el modelo guardado. Solo
 * un cambio explícito de la persona lo escribe, y solo entonces un vacío
 * significa borrado.
 */
export function changedSettings(
  values: Record<string, FormDataEntryValue | string | number | null | undefined>,
  mappingPath: string,
  current: OpenRouterSettings,
  editedModels: ReadonlySet<ModelField> = new Set(),
): OpenRouterSettingsUpdate {
  const model = (field: ModelField): string | null => {
    if (!editedModels.has(field)) return current[field];
    const value = values[field];
    return value ? String(value) : null;
  };
  const candidate: OpenRouterSettings = {
    base_url: String(values.base_url ?? ""),
    classifier_model: model("classifier_model"),
    commit_normalizer_model: model("commit_normalizer_model"),
    commit_normalizer_mapping: mappingPath ? { document: mappingPath } : {},
    embedding_model: model("embedding_model") ?? "",
    embedding_version: String(values.embedding_version ?? ""),
    embedding_dimensions: Number(values.embedding_dimensions),
  };
  const changed: OpenRouterSettingsUpdate = {};
  for (const key of Object.keys(candidate) as (keyof OpenRouterSettings)[]) {
    if (key === "classifier_model" && candidate[key] === null) {
      if (editedModels.has("classifier_model") && current.classifier_model !== null) {
        changed.clear_classifier_model = true;
      }
      continue;
    }
    if (JSON.stringify(candidate[key]) !== JSON.stringify(current[key])) {
      (changed as Record<string, unknown>)[key] = candidate[key];
    }
  }
  return changed;
}

/** Resuelve una ruta con puntos (`result.items.0.text`) en la respuesta JSON. */
export function resolvePath(payload: unknown, path: string): unknown {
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

/**
 * Opciones del selector, conservando una selección guardada que ya no aparezca
 * en el catálogo (modelo retirado o filtro de búsqueda activo).
 */
export function catalogOptions(
  models: CatalogItem[],
  selected: string | null | undefined,
): CatalogOption[] {
  const chosen = (selected ?? "").trim();
  const options: CatalogOption[] = models.map((model) => ({ id: model.id, model }));
  if (chosen && !models.some((model) => model.id === chosen)) {
    options.unshift({ id: chosen, model: null });
  }
  return options;
}
