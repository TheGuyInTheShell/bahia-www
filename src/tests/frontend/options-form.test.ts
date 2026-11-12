import assert from "node:assert/strict";
import test from "node:test";

import {
  catalogOptions,
  changedSettings,
  resolvePath,
  type CatalogItem,
  type OpenRouterSettings,
} from "../../app/assets/ts/pages/options-form.ts";

const current: OpenRouterSettings = {
  base_url: "https://openrouter.ai/api/v1",
  classifier_model: "vendor/classifier",
  commit_normalizer_model: "vendor/normalizer",
  commit_normalizer_mapping: { document: "result.document" },
  embedding_model: "baai/bge-m3",
  embedding_version: "1",
  embedding_dimensions: 1024,
};

function formValues(overrides: Record<string, string> = {}): Record<string, string> {
  return {
    base_url: current.base_url,
    classifier_model: current.classifier_model ?? "",
    commit_normalizer_model: current.commit_normalizer_model ?? "",
    embedding_model: current.embedding_model,
    embedding_version: current.embedding_version,
    embedding_dimensions: String(current.embedding_dimensions),
    ...overrides,
  };
}

function model(id: string): CatalogItem {
  return {
    id,
    name: id,
    provider: null,
    input_modalities: ["text"],
    output_modalities: ["text"],
    supported_parameters: ["response_format"],
    compatible: true,
    input_price_per_million: 0,
    output_price_per_million: 0,
  };
}

test("an untouched empty classifier selector never deletes the persisted model", () => {
  const payload = changedSettings(
    formValues({ classifier_model: "" }),
    current.commit_normalizer_mapping.document,
    current,
    new Set(),
  );

  assert.equal("classifier_model" in payload, false);
});

test("an untouched empty normalizer and embedding selector are not written either", () => {
  const payload = changedSettings(
    formValues({ commit_normalizer_model: "", embedding_model: "" }),
    current.commit_normalizer_mapping.document,
    current,
    new Set(),
  );

  assert.equal("commit_normalizer_model" in payload, false);
  assert.equal("embedding_model" in payload, false);
});

test("a model the person selected explicitly is written", () => {
  const payload = changedSettings(
    formValues({ classifier_model: "vendor/new-classifier" }),
    current.commit_normalizer_mapping.document,
    current,
    new Set(["classifier_model"]),
  );

  assert.equal(payload.classifier_model, "vendor/new-classifier");
});

test("clearing a model the person changed explicitly uses the clear flag", () => {
  const payload = changedSettings(
    formValues({ classifier_model: "" }),
    current.commit_normalizer_mapping.document,
    current,
    new Set(["classifier_model"]),
  );

  assert.equal(payload.clear_classifier_model, true);
  assert.equal("classifier_model" in payload, false);
});

test("a form that matches the loaded settings sends nothing", () => {
  const payload = changedSettings(
    formValues(),
    current.commit_normalizer_mapping.document,
    current,
    new Set(),
  );

  assert.deepEqual(payload, {});
});

test("resolvePath walks objects and arrays and rejects a missing path", () => {
  const payload = { result: { items: [{ text: "first" }] } };

  assert.equal(resolvePath(payload, "result.items.0.text"), "first");
  assert.equal(resolvePath(payload, "result.items.first"), undefined);
  assert.equal(resolvePath(payload, "result.missing.text"), undefined);
  assert.equal(resolvePath(payload, " "), undefined);
});

test("catalogOptions keeps a saved selection that the catalog no longer offers", () => {
  const options = catalogOptions([model("vendor/available")], "vendor/retired");

  assert.deepEqual(options.map((option) => option.id), ["vendor/retired", "vendor/available"]);
  assert.equal(options[0].model, null);
});

test("catalogOptions does not duplicate a selection that is already listed", () => {
  const options = catalogOptions([model("vendor/available")], "vendor/available");

  assert.equal(options.length, 1);
  assert.notEqual(options[0].model, null);
});

test("catalogOptions ignores an empty selection", () => {
  assert.deepEqual(catalogOptions([], "").length, 0);
  assert.deepEqual(catalogOptions([], null).length, 0);
});
