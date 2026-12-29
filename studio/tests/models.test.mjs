import assert from "node:assert/strict";
import test from "node:test";

import {
  initialModel,
  legacyModel,
  modelLabel,
  providerLabel,
} from "../src/studio/models.ts";

const config = {
  models: [
    { id: "first", name: "First" },
    { id: "second", name: "Second" },
  ],
  default_model: "second",
};

test("a fresh composer uses the server default and respects available choices", () => {
  assert.equal(initialModel(config, null), "second");
  assert.equal(initialModel(config, "first"), "first");
  assert.equal(initialModel(config, "retired"), "second");
});

test("saved lesson labels use their own author, including retired and historical models", () => {
  assert.equal(modelLabel(config.models, "first"), "First");
  assert.equal(modelLabel(config.models, legacyModel), "Sarvam 105B");
  assert.equal(modelLabel(config.models, "retired"), "retired");
});

test("same-name providers stay distinct for remembered choices and lesson history", () => {
  const models = [
    { id: "qwen38-27b", name: "Qwen 3.8 27B", provider: "sarvam" },
    { id: "qwen-3.8-27b", name: "Qwen 3.8 27B", provider: "cerebras" },
    { id: "inkling-2-small", name: "Inkling 2 Small", provider: "cerebras" },
    { id: "gpt-oss-120b", name: "GPT-OSS 120B", provider: "cerebras" },
  ];
  const catalog = { models, default_model: "inkling-2-small" };
  assert.equal(initialModel(catalog, null), "inkling-2-small");
  for (const { id } of models) assert.equal(initialModel(catalog, id), id);
  assert.deepEqual(
    models.map((model) => modelLabel(models, model.id)),
    [
      "Qwen 3.8 27B · Sarvam",
      "Qwen 3.8 27B · Cerebras",
      "Inkling 2 Small · Cerebras",
      "GPT-OSS 120B · Cerebras",
    ],
  );
  assert.equal(providerLabel(models[0]), "Sarvam Token Factory");
  assert.equal(providerLabel(models[1]), "Cerebras");
  assert.equal(providerLabel(config.models[0]), "Sarvam Token Factory");
  assert.equal(modelLabel([models[0]], models[1].id), models[1].id);
});
