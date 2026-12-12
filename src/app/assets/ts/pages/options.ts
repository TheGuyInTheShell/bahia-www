import { translate } from "../lib/i18n";
import { notifyError, notifySuccess } from "../includes/toast";
import {
  catalogOptions,
  changedSettings,
  resolvePath,
  type Capability,
  type CatalogItem,
  type CatalogOption,
  type ModelField,
  type OpenRouterSettings,
  type ProbeResponse,
} from "./options-form";

const m = (
  key: string,
  fallback: string,
  values: Record<string, string | number> = {},
) => translate(`scripts.pages.options.${key}`, fallback, values);

const csrfToken = () =>
  document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content ??
  "";

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    credentials: "same-origin",
    ...init,
    headers: {
      ...(init?.headers ?? {}),
      ...(init?.method && init.method !== "GET"
        ? { "X-CSRF-Token": csrfToken() }
        : {}),
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const message = body?.error?.message ?? body?.detail;
    throw new Error(
      typeof message === "string"
        ? message
        : `Request failed (${response.status})`,
    );
  }
  return response.json() as Promise<T>;
}

type Tone = "neutral" | "ok" | "bad" | "warning" | "info";
type ProbeKind = "idle" | "json" | "not_json" | "other";
type OAuthClientProfile = {
  provider: "gemini" | "perplexity";
  name: string;
  client_id: string;
  redirect_uris: string[];
  token_endpoint_auth_method: "client_secret_post" | "client_secret_basic";
};
type OAuthClientProfileDraft = {
  provider: OAuthClientProfile["provider"];
  name: string;
  redirect_uris: string;
  token_endpoint_auth_method: OAuthClientProfile["token_endpoint_auth_method"];
};

type Draft = {
  base_url: string;
  classifier_model: string;
  commit_normalizer_model: string;
  embedding_model: string;
  embedding_version: string;
  embedding_dimensions: number;
};

type OptionsPageState = {
  loading: boolean;
  saving: boolean;
  savingMapping: boolean;
  probing: boolean;
  message: string;
  settings: OpenRouterSettings | null;
  draft: Draft;
  edited: Record<ModelField, boolean>;
  queries: Record<Capability, string>;
  catalogs: Record<Capability, CatalogItem[]>;
  sequences: Partial<Record<Capability, number>>;
  savedMapping: string;
  mappingPath: string;
  probeKind: ProbeKind;
  probeTone: Tone;
  probeBadge: string;
  probeMeta: string;
  probeJson: string;
  probeAnswer: string;
  probeMessage: string;
  probePayload: unknown;
  oauthProfiles: OAuthClientProfile[];
  oauthDraft: OAuthClientProfileDraft;
  oauthEdit: OAuthClientProfileDraft;
  editingOAuthClientId: string;
  oauthSecret: string;
  savingOAuth: boolean;

  readonly probeVisible: boolean;
  readonly mappingValid: boolean;
  readonly mappingStatusText: string;
  readonly mappingStatusClass: string;
  readonly mappingPreviewText: string;
  readonly mappingPreviewTitle: string;
  readonly mappingSavedVisible: boolean;
  readonly canSaveMapping: boolean;

  init(): Promise<void>;
  apply(settings: OpenRouterSettings): void;
  editedSet(): Set<ModelField>;
  markEdited(field: ModelField): void;
  loadSettings(): Promise<void>;
  loadModels(capability: Capability, refresh?: boolean): Promise<void>;
  refreshCatalogs(): Promise<void>;
  search(capability: Capability): Promise<void>;
  resetProbe(): void;
  renderProbe(data: ProbeResponse): void;
  probe(): Promise<void>;
  save(): Promise<void>;
  saveMapping(): Promise<void>;
  resetMapping(): void;
  options(capability: Capability): CatalogOption[];
  priceLabel(model: CatalogItem): string;
  modelLabel(model: CatalogItem): string;
  savedLabel(id: string): string;
  decisionLabel(model: CatalogItem): string;
  loadOAuthProfiles(): Promise<void>;
  createOAuthProfile(): Promise<void>;
  beginOAuthEdit(profile: OAuthClientProfile): void;
  cancelOAuthEdit(): void;
  updateOAuthProfile(clientId: string): Promise<void>;
  deleteOAuthProfile(clientId: string): Promise<void>;
};

const MODEL_FIELDS: ModelField[] = [
  "classifier_model",
  "commit_normalizer_model",
  "embedding_model",
];

const CAPABILITIES: Capability[] = [
  "classifier",
  "commit-normalizer",
  "embedding",
  "jev-decision",
];

/**
 * Estado de la página de Options.
 *
 * Alpine es dueño de lo reactivo y de lo que se ve; este módulo conserva las
 * llamadas HTTP y los helpers puros. La integración con el resto de la app es
 * la misma que en `sign/in`: la página registra su componente en `alpine:init`
 * y deja que el runtime único de `ts/index.js` lo arranque. Los métodos mutan
 * `this` —el proxy reactivo de Alpine—, nunca el objeto original.
 */
function optionsPage(): OptionsPageState {
  return {
    loading: true,
    saving: false,
    savingMapping: false,
    probing: false,
    message: "",
    settings: null,
    draft: {
      base_url: "",
      classifier_model: "",
      commit_normalizer_model: "",
      embedding_model: "",
      embedding_version: "",
      embedding_dimensions: 1024,
    },
    edited: {
      classifier_model: false,
      commit_normalizer_model: false,
      embedding_model: false,
    },
    queries: {
      classifier: "",
      "commit-normalizer": "",
      embedding: "",
      "jev-decision": "",
    },
    catalogs: {
      classifier: [],
      "commit-normalizer": [],
      embedding: [],
      "jev-decision": [],
    },
    sequences: {},
    savedMapping: "",
    mappingPath: "",
    probeKind: "idle",
    probeTone: "neutral",
    probeBadge: "",
    probeMeta: "",
    probeJson: "",
    probeAnswer: "",
    probeMessage: "",
    probePayload: null,
    oauthProfiles: [],
    oauthDraft: {
      provider: "gemini",
      name: "",
      redirect_uris: "",
      token_endpoint_auth_method: "client_secret_post",
    },
    oauthEdit: {
      provider: "gemini",
      name: "",
      redirect_uris: "",
      token_endpoint_auth_method: "client_secret_post",
    },
    editingOAuthClientId: "",
    oauthSecret: "",
    savingOAuth: false,

    get probeVisible(): boolean {
      return this.probeKind !== "idle";
    },

    get mappingValid(): boolean {
      if (this.probePayload === null) return false;
      const resolved = resolvePath(this.probePayload, this.mappingPath);
      return typeof resolved === "string" && resolved.trim().length > 0;
    },

    get mappingStatusText(): string {
      if (this.probePayload === null) {
        return this.probeKind === "not_json"
          ? m("no_json", "Sin respuesta JSON")
          : m("mapping_hint", "Prueba el modelo para validar la ruta");
      }
      return this.mappingValid
        ? m("mapping_valid", "Resuelve a string")
        : m("mapping_invalid", "No resuelve a string");
    },

    get mappingStatusClass(): string {
      if (this.probePayload === null) {
        return this.probeKind === "not_json"
          ? "text-xs font-medium text-error"
          : "text-xs font-medium text-base-content/60";
      }
      return this.mappingValid
        ? "text-xs font-medium text-success"
        : "text-xs font-medium text-error";
    },

    get mappingPreviewText(): string {
      if (this.probePayload === null) return "—";
      if (!this.mappingValid) {
        return m("mapping_missing", "La ruta no existe o no devuelve texto.");
      }
      return String(resolvePath(this.probePayload, this.mappingPath))
        .replace(/\s+/g, " ")
        .trim();
    },

    get mappingPreviewTitle(): string {
      return this.probePayload !== null && this.mappingValid
        ? String(resolvePath(this.probePayload, this.mappingPath))
        : "";
    },

    get mappingSavedVisible(): boolean {
      return this.mappingValid && this.mappingPath.trim() === this.savedMapping;
    },

    get canSaveMapping(): boolean {
      return this.mappingValid && this.mappingPath.trim() !== this.savedMapping;
    },

    async init(): Promise<void> {
      await Promise.all([this.loadSettings(), this.loadOAuthProfiles()]);
    },

    async loadOAuthProfiles(): Promise<void> {
      try {
        this.oauthProfiles = await request<OAuthClientProfile[]>(
          "/api/v1/options/oauth/clients",
        );
      } catch (error) {
        notifyError(
          error instanceof Error
            ? error.message
            : m(
                "oauth_load_error",
                "No se pudieron cargar los perfiles OAuth.",
              ),
        );
      }
    },

    async createOAuthProfile(): Promise<void> {
      const draft = this.oauthDraft;
      this.savingOAuth = true;
      this.oauthSecret = "";
      try {
        const created = await request<
          OAuthClientProfile & { client_secret: string }
        >("/api/v1/options/oauth/clients", {
          method: "POST",
          body: JSON.stringify({
            provider: draft.provider,
            name: draft.name.trim(),
            redirect_uris: draft.redirect_uris
              .split(/\r?\n/)
              .map((uri) => uri.trim())
              .filter(Boolean),
            token_endpoint_auth_method: draft.token_endpoint_auth_method,
          }),
        });
        this.oauthSecret = created.client_secret;
        this.oauthProfiles = [created, ...this.oauthProfiles];
        this.oauthDraft.name = "";
        this.oauthDraft.redirect_uris = "";
        notifySuccess(
          m(
            "oauth_created",
            "Perfil creado. Copia el secreto ahora; no volverá a mostrarse.",
          ),
        );
      } catch (error) {
        notifyError(
          error instanceof Error
            ? error.message
            : m("oauth_create_error", "No se pudo crear el perfil OAuth."),
        );
      } finally {
        this.savingOAuth = false;
      }
    },

    beginOAuthEdit(profile: OAuthClientProfile): void {
      this.editingOAuthClientId = profile.client_id;
      this.oauthEdit = {
        provider: profile.provider,
        name: profile.name,
        redirect_uris: profile.redirect_uris.join("\n"),
        token_endpoint_auth_method: profile.token_endpoint_auth_method,
      };
    },

    cancelOAuthEdit(): void {
      this.editingOAuthClientId = "";
    },

    async updateOAuthProfile(clientId: string): Promise<void> {
      this.savingOAuth = true;
      try {
        await request<OAuthClientProfile>(
          `/api/v1/options/oauth/clients/${encodeURIComponent(clientId)}`,
          {
            method: "PUT",
            body: JSON.stringify({
              name: this.oauthEdit.name.trim(),
              redirect_uris: this.oauthEdit.redirect_uris
                .split(/\r?\n/)
                .map((uri) => uri.trim())
                .filter(Boolean),
              token_endpoint_auth_method:
                this.oauthEdit.token_endpoint_auth_method,
            }),
          },
        );
        await this.loadOAuthProfiles();
        this.editingOAuthClientId = "";
        notifySuccess(m("oauth_updated", "Perfil actualizado."));
      } catch (error) {
        notifyError(
          error instanceof Error
            ? error.message
            : m("oauth_update_error", "No se pudo actualizar el perfil OAuth."),
        );
      } finally {
        this.savingOAuth = false;
      }
    },

    async deleteOAuthProfile(clientId: string): Promise<void> {
      if (
        !window.confirm(
          m("oauth_delete_confirm", "¿Eliminar este perfil OAuth?"),
        )
      )
        return;
      this.savingOAuth = true;
      try {
        await request(
          `/api/v1/options/oauth/clients/${encodeURIComponent(clientId)}`,
          {
            method: "DELETE",
          },
        );
        this.oauthProfiles = this.oauthProfiles.filter(
          (profile) => profile.client_id !== clientId,
        );
        if (this.editingOAuthClientId === clientId)
          this.editingOAuthClientId = "";
        notifySuccess(m("oauth_deleted", "Perfil eliminado."));
      } catch (error) {
        notifyError(
          error instanceof Error
            ? error.message
            : m("oauth_delete_error", "No se pudo eliminar el perfil OAuth."),
        );
      } finally {
        this.savingOAuth = false;
      }
    },

    apply(settings: OpenRouterSettings): void {
      this.settings = settings;
      this.draft = {
        base_url: settings.base_url,
        classifier_model: settings.classifier_model ?? "",
        commit_normalizer_model: settings.commit_normalizer_model ?? "",
        embedding_model: settings.embedding_model,
        embedding_version: settings.embedding_version,
        embedding_dimensions: settings.embedding_dimensions,
      };
      this.savedMapping = settings.commit_normalizer_mapping?.document ?? "";
      this.mappingPath = this.savedMapping;
    },

    editedSet(): Set<ModelField> {
      return new Set(MODEL_FIELDS.filter((field) => this.edited[field]));
    },

    markEdited(field: ModelField): void {
      this.edited[field] = true;
    },

    async loadSettings(): Promise<void> {
      this.loading = true;
      try {
        const settings = await request<OpenRouterSettings>(
          "/api/v1/options/ai/openrouter",
        );
        this.apply(settings);
        await Promise.all(
          CAPABILITIES.map((capability) => this.loadModels(capability)),
        );
      } catch {
        this.message = m(
          "load_error",
          "No se pudieron cargar las opciones. Intenta actualizar el catálogo o vuelve a cargar la página.",
        );
      } finally {
        this.loading = false;
      }
    },

    async loadModels(capability: Capability, refresh = false): Promise<void> {
      const sequence = (this.sequences[capability] ?? 0) + 1;
      this.sequences[capability] = sequence;
      const url = new URL("/api/v1/options/ai/models", window.location.origin);
      url.searchParams.set("capability", capability);
      url.searchParams.set("q", this.queries[capability]);
      const result = await request<{ data: CatalogItem[] }>(
        refresh
          ? "/api/v1/options/ai/models/refresh?" + url.searchParams.toString()
          : url.toString(),
        refresh ? { method: "POST" } : undefined,
      );
      // Una respuesta fuera de orden no puede pisar el catálogo vigente.
      if (this.sequences[capability] !== sequence) return;
      this.catalogs[capability] = result.data ?? [];
    },

    async refreshCatalogs(): Promise<void> {
      try {
        await Promise.all(
          CAPABILITIES.map((capability) => this.loadModels(capability, true)),
        );
        this.message = m("catalog_updated", "Catálogo actualizado.");
      } catch {
        this.message = m(
          "catalog_update_error",
          "No se pudo actualizar el catálogo. Las opciones guardadas se conservan.",
        );
      }
    },

    async search(capability: Capability): Promise<void> {
      try {
        await this.loadModels(capability);
      } catch {
        this.message =
          capability === "jev-decision"
            ? m(
                "decision_catalog_error",
                "No se pudo consultar el catálogo de modelos de decisiones.",
              )
            : m(
                "catalog_error",
                "No se pudo consultar el catálogo. La selección guardada no ha cambiado.",
              );
      }
    },

    resetProbe(): void {
      this.probeKind = "idle";
      this.probePayload = null;
      this.probeTone = "neutral";
      this.probeBadge = "";
      this.probeMeta = "";
      this.probeJson = "";
      this.probeAnswer = "";
      this.probeMessage = "";
    },

    renderProbe(data: ProbeResponse): void {
      this.probeMeta =
        data.routed_model || data.model
          ? `${data.routed_model || data.model} · ${data.latency_ms} ms`
          : "";
      this.probeJson = "";
      this.probeAnswer = "";
      this.probeMessage = "";

      if (data.status === "json") {
        this.probeKind = "json";
        this.probeTone = "ok";
        this.probeBadge = m("json_valid", "JSON válido");
        this.probePayload = data.payload;
        this.probeJson = JSON.stringify(data.payload, null, 2);
        if (!this.savedMapping && !this.mappingPath.trim()) {
          const document = resolvePath(data.payload, "document");
          if (typeof document === "string") this.mappingPath = "document";
        }
        return;
      }

      this.probePayload = null;
      if (data.status === "not_json") {
        this.probeKind = "not_json";
        this.probeTone = "bad";
        this.probeBadge = m("not_json", "No es JSON");
        this.probeAnswer = data.content || "(respuesta vacía)";
        return;
      }

      this.probeKind = "other";
      this.probeTone = "warning";
      this.probeBadge = m("no_response", "Sin respuesta");
      this.probeMessage =
        data.message ||
        m("probe_failed", "No se pudo obtener una respuesta del modelo.");
    },

    async probe(): Promise<void> {
      const model = this.draft.commit_normalizer_model;
      if (!model) {
        this.message = m(
          "select_model",
          "Selecciona un modelo antes de probarlo.",
        );
        return;
      }
      this.probing = true;
      this.probeKind = "json";
      this.probeJson = "";
      this.probeAnswer = "";
      this.probeMessage = "";
      this.probeMeta = "";
      this.probeTone = "info";
      this.probeBadge = m("probe_loading", "Consultando modelo");
      this.message = "";
      try {
        const result = await request<ProbeResponse>(
          "/api/v1/options/ai/openrouter/probe",
          {
            method: "POST",
            body: JSON.stringify({ model }),
          },
        );
        this.renderProbe(result);
      } catch {
        this.probeKind = "other";
        this.probePayload = null;
        this.probeTone = "bad";
        this.probeBadge = m("error", "Error");
        this.probeMessage = m(
          "probe_error",
          "No se pudo probar el modelo. Intenta de nuevo.",
        );
      } finally {
        this.probing = false;
      }
    },

    async save(): Promise<void> {
      if (!this.settings) {
        this.message = m(
          "options_not_loaded",
          "Carga las opciones antes de guardar.",
        );
        return;
      }
      const mappingPath = this.mappingPath.trim();
      if (
        mappingPath &&
        mappingPath !== this.savedMapping &&
        !this.mappingValid
      ) {
        this.message = m(
          "mapping_invalid_submit",
          "La ruta del mapeo no resuelve a un texto en la respuesta probada.",
        );
        return;
      }

      const payload = changedSettings(
        this.draft,
        mappingPath,
        this.settings,
        this.editedSet(),
      );
      if (Object.keys(payload).length === 0) {
        this.message = m("options_unchanged", "No hay cambios que guardar.");
        return;
      }

      this.saving = true;
      this.message = "";
      try {
        const settings = await request<OpenRouterSettings>(
          "/api/v1/options/ai/openrouter",
          { method: "PUT", body: JSON.stringify(payload) },
        );
        this.apply(settings);
        for (const field of MODEL_FIELDS) this.edited[field] = false;
        this.message = m("options_saved", "Opciones guardadas.");
      } catch {
        this.message = m(
          "options_save_error",
          "No se pudieron guardar las opciones. La selección actual se conserva.",
        );
      } finally {
        this.saving = false;
      }
    },

    async saveMapping(): Promise<void> {
      if (!this.canSaveMapping) return;
      const path = this.mappingPath.trim();
      this.savingMapping = true;
      try {
        const settings = await request<OpenRouterSettings>(
          "/api/v1/options/ai/openrouter",
          {
            method: "PUT",
            body: JSON.stringify({
              commit_normalizer_mapping: { document: path },
            }),
          },
        );
        this.settings = settings;
        this.savedMapping = path;
        this.message = m("mapping_saved", "Mapeo guardado.");
      } catch {
        this.message = m("mapping_save_error", "No se pudo guardar el mapeo.");
      } finally {
        this.savingMapping = false;
      }
    },

    resetMapping(): void {
      this.mappingPath = this.savedMapping;
    },

    options(capability: Capability): CatalogOption[] {
      const selected =
        capability === "classifier"
          ? this.draft.classifier_model
          : capability === "commit-normalizer"
            ? this.draft.commit_normalizer_model
            : capability === "embedding"
              ? this.draft.embedding_model
              : null;
      return catalogOptions(this.catalogs[capability], selected);
    },

    priceLabel(model: CatalogItem): string {
      const input = model.input_price_per_million;
      const output = model.output_price_per_million;
      if (input === null || output === null) {
        return m("price_unavailable", "precio no disponible");
      }
      if (input === 0 && output === 0) return m("price_free", "Gratis");
      const amount = (value: number) =>
        `$${value < 0.01 ? value.toFixed(4) : value.toFixed(2)}`;
      return m(
        "price_format",
        "{input} entrada · {output} salida por 1M tokens",
        {
          input: amount(input),
          output: amount(output),
        },
      );
    },

    modelLabel(model: CatalogItem): string {
      return `${model.name} — ${model.id} · ${this.priceLabel(model)}`;
    },

    savedLabel(id: string): string {
      return m("saved_selection", "{id} (selección guardada)", { id });
    },

    decisionLabel(model: CatalogItem): string {
      return `${model.name} — ${model.id} · ${model.input_modalities.join("+")} → ${model.output_modalities.join("+")} · ${model.provider ?? ""} · parameters: ${model.supported_parameters.join(", ") || "none"}`;
    },
  };
}

const register = () => window.Alpine.data("optionsPage", optionsPage);
if (window.Alpine) {
  register();
} else {
  document.addEventListener("alpine:init", register);
}
