import assert from "node:assert/strict";
import test from "node:test";

import {
  explainerOptions,
  initialModel,
  legacyModel,
  modelLabel,
  providerLabel,
} from "../src/studio/models.ts";

test("rank Sarvam lesson choices without losing IDs, defaults or saved preferences", () => {
  const models = [
    { id: "glm5.3", name: "GLM 5.3", provider: "sarvam" },
    { id: "qwen38-27b", name: "Qwen 3.8 27B", provider: "sarvam" },
    { id: "inkling-2-small", name: "Inkling 2 Small", provider: "cerebras" },
    { id: "deepseekv4.1-flash-1017", name: "DeepSeek V4.1 Flash 1017" },
    { id: "qwen-3.8-27b", name: "Qwen 3.8 27B", provider: "cerebras" },
    {
      id: "deepseekv4.1-flash-1017-interactive",
      name: "Interactive",
      provider: "sarvam",
    },
  ];
  const default_model = "inkling-2-small";
  const options = explainerOptions(Object.freeze(models), default_model);
  assert.deepEqual(
    options.map((item) => item.value),
    [
      "deepseekv4.1-flash-1017-interactive",
      "qwen38-27b",
      "inkling-2-small",
      "qwen-3.8-27b",
      "glm5.3",
      "deepseekv4.1-flash-1017",
    ],
  );
  assert.deepEqual(
    options.map((item) => item.badge?.label),
    [
      "Reliable",
      "Reliable",
      undefined,
      undefined,
      "May be less reliable",
      "May be less reliable",
    ],
  );
  assert.equal(options[2].description, "Cerebras · Default");
  assert.equal(options[1].selectedLabel, "Qwen 3.8 27B · Sarvam");
  assert.equal(options[3].selectedLabel, "Qwen 3.8 27B · Cerebras");
  assert.equal(initialModel({ models, default_model }, "glm5.3"), "glm5.3");
  assert.deepEqual(explainerOptions([], default_model), []);
});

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
