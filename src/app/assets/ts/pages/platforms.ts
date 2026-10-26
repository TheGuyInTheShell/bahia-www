import { translate } from "../lib/i18n";

const labels: Record<string, string> = {
  "page.platforms.title": "Chat platforms",
  "page.platforms.subtitle": "Declarative manifests validated by the extension before interacting with each chat.",
  "page.platforms.platform": "Platform",
  "page.common.version": "Version",
  "page.common.status": "Status",
  "page.platforms.enabled": "Enabled",
  "page.platforms.empty": "No platform manifests have been configured yet.",
  "page.platforms.manifest_id": "Manifest ID",
  "page.platforms.schema_version": "Schema version",
  "page.platforms.client": "Client",
  "page.platforms.domains": "Domains (one per line)",
  "page.platforms.compatibility_min": "Minimum extension version",
  "page.platforms.compatibility_max": "Maximum extension version (exclusive)",
  "page.platforms.message_container": "Message container selector",
  "page.platforms.message_body": "Message body selector",
  "page.platforms.message_role": "Message role selector",
  "page.platforms.composer": "Composer selector",
  "page.platforms.send_control": "Send control selector (optional)",
  "page.platforms.user_roles": "User role values (one per line)",
  "page.platforms.assistant_roles": "Assistant role values (one per line)",
  "page.platforms.composer_kind": "Composer type",
  "page.platforms.submit_mode": "Submission mode",
  "page.platforms.issued_at": "Issued at",
  "page.platforms.form_help": "Fill in the declarative manifest fields. Scripts and unknown fields are rejected.",
  "page.platforms.create": "Save as draft",
  "page.platforms.edit": "Edit",
  "page.platforms.cancel_edit": "Cancel edit",
  "page.platforms.view_snapshot": "View snapshot",
  "page.platforms.publish": "Publish",
  "page.platforms.saving": "Saving draft",
  "page.platforms.saving_edit": "Publishing edited manifest",
  "page.platforms.publishing": "Publishing manifest",
  "page.platforms.created": "Draft saved.",
  "page.platforms.edited": "Manifest updated and published.",
  "page.platforms.published": "Manifest published.",
  "page.platforms.create_error": "Could not save the draft. Check the fields and your access.",
  "page.platforms.edit_error": "Could not update this manifest.",
  "page.platforms.publish_error": "Could not publish this manifest.",
  "page.platforms.enabled_yes": "Yes",
  "page.platforms.enabled_no": "No",
  "page.common.save": "Save",
};

for (const [key, fallback] of Object.entries(labels)) {
  document.querySelectorAll<HTMLElement>(`[data-i18n="${key}"]`).forEach((element) => {
    element.textContent = translate(key, fallback);
  });
}

const csrfToken = () => document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content ?? "";
const status = document.querySelector<HTMLElement>("#platform-manifest-status");
const form = document.querySelector<HTMLFormElement>("#platform-manifest-form");
const manifestsBody = document.querySelector<HTMLTableSectionElement>("#platform-manifests-body");
const manifestsContainer = document.querySelector<HTMLElement>("#platform-manifests-container");
const emptyState = document.querySelector<HTMLElement>("#platform-manifests-empty");
const cancelEdit = document.querySelector<HTMLButtonElement>("#platform-manifest-cancel");
const formFields = () => [...(form?.querySelectorAll<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>("[name]") ?? [])];

type ManifestRecord = {
  manifest_id: string; version: string; schema_version: number; client: string; domains: string[];
  extension_compatibility: { min: string; max_exclusive: string };
  selectors: { message_container: string; message_body: string; message_role: string; composer: string; send_control: string | null };
  role_values: { user: string[]; assistant: string[] };
  composer_kind: string; submit_mode: string; issued_at: string;
};
type ManifestRow = { manifest_id: string; version: string; status: string; enabled: boolean; manifest?: ManifestRecord };
const GEMINI_SEND_CONTROL = '#xap-skip-link-target > div > chat-window > div.xap-uploader-dropzone.chat-container.ng-trigger.ng-trigger-chatHistoryImmersiveTransitions > input-container > div > input-area-v2 > div > fieldset > div > div.trailing-actions-wrapper.ng-tns-c3751541948-4 > div > div.mat-mdc-tooltip-trigger.send-button-container.visible.persistent-mic.ng-tns-c3751541948-4.inner.is-mobile-device.lm-enabled.ng-trigger.ng-trigger-sendButtonVisibility.ng-star-inserted > gem-icon-button > button ';

const translateAll = (key: string, fallback: string) => {
  document.querySelectorAll<HTMLElement>(`[data-i18n="${key}"]`).forEach((element) => {
    element.textContent = translate(key, fallback);
  });
};

const setLoading = (button: HTMLButtonElement, key: string) => {
  button.dataset.originalLabel = button.textContent?.trim() ?? "";
  button.disabled = true;
  const spinner = document.createElement("span");
  spinner.className = "loading loading-spinner loading-xs";
  spinner.setAttribute("aria-hidden", "true");
  const accessibleLabel = document.createElement("span");
  accessibleLabel.className = "sr-only";
  accessibleLabel.textContent = translate(key, key === "page.platforms.saving" ? "Saving draft" : "Publishing manifest");
  button.replaceChildren(spinner, accessibleLabel);
};

const restoreButton = (button: HTMLButtonElement) => {
  button.textContent = button.dataset.originalLabel ?? "";
  button.disabled = false;
};

function setFormMode(mode: "create" | "edit") {
  if (!form) return;
  form.dataset.mode = mode;
  const button = form.querySelector<HTMLButtonElement>('button[type="submit"]');
  if (button) button.textContent = translate(mode === "edit" ? "page.common.save" : "page.platforms.create", mode === "edit" ? "Save" : "Save as draft");
  if (cancelEdit) cancelEdit.hidden = mode !== "edit";
  const id = form.elements.namedItem("manifest_id") as HTMLInputElement | null;
  if (id) id.readOnly = mode === "edit";
}

function resetForm() {
  form?.reset();
  const source = document.querySelector<HTMLInputElement>("#platform-manifest-source-version");
  if (source) source.value = "";
  setFormMode("create");
}

function loadManifest(manifest: ManifestRecord, sourceVersion: string) {
  if (!form) return;
  const semver = /^(\d+)\.(\d+)\.(\d+)/.exec(sourceVersion);
  const nextVersion = semver ? `${semver[1]}.${semver[2]}.${Number(semver[3]) + 1}` : manifest.version;
  const values: Record<string, string> = {
    manifest_id: manifest.manifest_id,
    version: nextVersion,
    schema_version: String(manifest.schema_version),
    client: manifest.client,
    domains: manifest.domains.join("\n"),
    "extension_compatibility.min": manifest.extension_compatibility.min,
    "extension_compatibility.max_exclusive": manifest.extension_compatibility.max_exclusive,
    "selectors.message_container": manifest.selectors.message_container,
    "selectors.message_body": manifest.selectors.message_body,
    "selectors.message_role": manifest.selectors.message_role,
    "selectors.composer": manifest.selectors.composer,
    "selectors.send_control": manifest.selectors.send_control ?? (manifest.manifest_id === "gemini-web" ? GEMINI_SEND_CONTROL : ""),
    "role_values.user": manifest.role_values.user.join("\n"),
    "role_values.assistant": manifest.role_values.assistant.join("\n"),
    composer_kind: manifest.composer_kind,
    submit_mode: manifest.manifest_id === "gemini-web" && !manifest.selectors.send_control ? "click_control" : manifest.submit_mode,
    issued_at: manifest.issued_at.slice(0, 16),
  };
  for (const field of formFields()) {
    const value = values[field.name];
    if (value !== undefined) field.value = value;
  }
  const source = document.querySelector<HTMLInputElement>("#platform-manifest-source-version");
  if (source) source.value = sourceVersion;
  setFormMode("edit");
  form.scrollIntoView({ behavior: "smooth", block: "start" });
}

function serializeForm(): ManifestRecord {
  if (!form) throw new Error("Manifest form is unavailable");
  const values = Object.fromEntries(formFields().map((field) => [field.name, field.name.startsWith("selectors.") ? field.value : field.value.trim()]));
  const lines = (name: string) => (values[name] ?? "").split(/\r?\n/).map((value) => value.trim()).filter(Boolean);
  const selector = (name: string) => values[`selectors.${name}`] || null;
  return {
    manifest_id: values.manifest_id,
    schema_version: Number(values.schema_version),
    version: values.version,
    client: values.client,
    domains: lines("domains"),
    extension_compatibility: { min: values["extension_compatibility.min"], max_exclusive: values["extension_compatibility.max_exclusive"] },
    selectors: {
      message_container: selector("message_container")!, message_body: selector("message_body")!,
      message_role: selector("message_role")!, composer: selector("composer")!, send_control: selector("send_control"),
    },
    role_values: { user: lines("role_values.user"), assistant: lines("role_values.assistant") },
    composer_kind: values.composer_kind,
    submit_mode: values.submit_mode,
    issued_at: new Date(values.issued_at).toISOString(),
  };
}

function addManifestRow(manifest: ManifestRow) {
  if (!manifestsBody || !manifestsContainer) return;
  const row = document.createElement("tr");
  row.dataset.manifest = JSON.stringify(manifest.manifest ?? {});
  for (const value of [manifest.manifest_id, manifest.version, manifest.status, translate(manifest.enabled ? "page.platforms.enabled_yes" : "page.platforms.enabled_no", manifest.enabled ? "Yes" : "No")]) {
    const cell = document.createElement("td");
    cell.textContent = value;
    row.append(cell);
  }
  const actions = document.createElement("td");
  row.append(actions);
  manifestsBody.append(row);
  renderActions(row, manifest);
  manifestsContainer.hidden = false;
  manifestsContainer.classList.remove("hidden");
  if (emptyState) {
    emptyState.hidden = true;
    emptyState.classList.add("hidden");
  }
}

function renderActions(row: HTMLTableRowElement, manifest: ManifestRow) {
  const actions = row.cells[4];
  if (!actions) return;
  actions.replaceChildren();
  if (manifest.status === "draft") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-sm btn-outline";
    button.dataset.publish = manifest.manifest_id;
    button.dataset.version = manifest.version;
    button.textContent = translate("page.platforms.publish", "Publish");
    actions.append(button);
    bindPublishButtons();
  } else if (manifest.status === "published") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-sm btn-outline";
    button.dataset.edit = manifest.manifest_id;
    button.dataset.version = manifest.version;
    button.textContent = translate("page.platforms.edit", "Edit");
    actions.append(button);
  } else if (manifest.status === "snapshot") {
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.className = "btn btn-sm btn-ghost";
    summary.textContent = translate("page.platforms.view_snapshot", "View snapshot");
    const pre = document.createElement("pre");
    pre.className = "mt-2 max-w-3xl overflow-auto whitespace-pre-wrap";
    pre.textContent = JSON.stringify(manifest.manifest ?? JSON.parse(row.dataset.manifest ?? "{}"), null, 2);
    details.append(summary, pre);
    actions.append(details);
  }
}

function findRow(manifestId: string, version: string) {
  return [...(manifestsBody?.querySelectorAll<HTMLTableRowElement>("tr") ?? [])].find((row) =>
    row.cells[0]?.textContent === manifestId && row.cells[1]?.textContent === version,
  );
}

function updateManifestRow(manifest: ManifestRow) {
  const row = findRow(manifest.manifest_id, manifest.version);
  if (!row) return addManifestRow(manifest);
  row.cells[2].textContent = manifest.status;
  row.cells[3].textContent = translate(manifest.enabled ? "page.platforms.enabled_yes" : "page.platforms.enabled_no", manifest.enabled ? "Yes" : "No");
  if (manifest.manifest) row.dataset.manifest = JSON.stringify(manifest.manifest);
  renderActions(row, manifest);
}

manifestsBody?.addEventListener("click", (event) => {
  const button = (event.target as HTMLElement).closest<HTMLButtonElement>("[data-edit]");
  if (!button) return;
  const row = button.closest<HTMLTableRowElement>("tr");
  const version = button.dataset.version;
  if (!row || !version) return;
  try {
    loadManifest(JSON.parse(row.dataset.manifest ?? "{}") as ManifestRecord, version);
  } catch {
    if (status) status.textContent = translate("page.platforms.edit_error", "Could not update this manifest.");
  }
});

form?.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!status || !form) return;
  const button = form.querySelector<HTMLButtonElement>('button[type="submit"]');
  if (!button || button.disabled) return;
  const editing = form.dataset.mode === "edit";
  const sourceVersion = document.querySelector<HTMLInputElement>("#platform-manifest-source-version")?.value;
  setLoading(button, editing ? "page.platforms.saving_edit" : "page.platforms.saving");
  status.textContent = "";
  try {
    const manifest = serializeForm();
    const response = await fetch(editing
      ? `/api/v1/platforms/${encodeURIComponent(manifest.manifest_id)}/${encodeURIComponent(sourceVersion ?? "")}`
      : "/api/v1/platforms/", {
      method: editing ? "PUT" : "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
      body: JSON.stringify(manifest),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const saved = await response.json() as ManifestRow;
    if (editing && sourceVersion) {
      const previous = findRow(manifest.manifest_id, sourceVersion);
      if (previous) {
        previous.cells[2].textContent = "snapshot";
        previous.cells[3].textContent = translate("page.platforms.enabled_no", "No");
        renderActions(previous, { ...saved, version: sourceVersion, status: "snapshot", enabled: false, manifest: JSON.parse(previous.dataset.manifest ?? "{}") });
      }
    }
    updateManifestRow(saved);
    status.textContent = translate(editing ? "page.platforms.edited" : "page.platforms.created", editing ? "Manifest updated and published." : "Draft saved.");
    resetForm();
  } catch {
    status.textContent = translate(editing ? "page.platforms.edit_error" : "page.platforms.create_error", editing ? "Could not update this manifest." : "Could not save the draft. Check the fields and your access.");
  } finally {
    restoreButton(button);
  }
});

const manifestIdInput = form?.elements.namedItem("manifest_id") as HTMLInputElement | null;
manifestIdInput?.addEventListener("input", () => {
  if (manifestIdInput.value !== "gemini-web") return;
  const sendControl = form?.elements.namedItem("selectors.send_control") as HTMLInputElement | null;
  const submitMode = form?.elements.namedItem("submit_mode") as HTMLSelectElement | null;
  if (sendControl && !sendControl.value) sendControl.value = GEMINI_SEND_CONTROL;
  if (submitMode?.value === "disabled") submitMode.value = "click_control";
});

cancelEdit?.addEventListener("click", resetForm);

function bindPublishButtons() {
  document.querySelectorAll<HTMLButtonElement>("[data-publish]:not([data-bound])").forEach((button) => {
    button.dataset.bound = "true";
    button.addEventListener("click", async () => {
      if (!status) return;
      const { publish: manifestId, version } = button.dataset;
      if (!manifestId || !version || button.disabled) return;
      setLoading(button, "page.platforms.publishing");
      status.textContent = "";
      try {
        const response = await fetch(`/api/v1/platforms/${encodeURIComponent(manifestId)}/${encodeURIComponent(version)}/publish`, {
          method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrfToken() },
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        updateManifestRow(await response.json() as ManifestRow);
        status.textContent = translate("page.platforms.published", "Manifest published.");
      } catch {
        status.textContent = translate("page.platforms.publish_error", "Could not publish this manifest.");
        restoreButton(button);
      }
    });
  });
}

bindPublishButtons();
