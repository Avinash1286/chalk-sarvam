export type Model = {
  id: string;
  name: string;
  // Earlier Studio gateways only offered Sarvam and omitted this field.
  provider?: "sarvam" | "cerebras";
};

export function providerLabel(model: Model) {
  return model.provider === "cerebras" ? "Cerebras" : "Sarvam Token Factory";
}

// Lessons and pending requests saved before the picker used this exact model.
// A future deployment changing its default must not relabel them.
export const legacyModel = "sarvam-105b";

export function modelLabel(models: Model[], id: string) {
  const model = models.find((entry) => entry.id === id);
  if (!model) return id === legacyModel ? "Sarvam 105B" : id;
  if (model.provider === "cerebras") return model.name + " · Cerebras";
  // Keep familiar labels short but disambiguate the same model on two hosts.
  return models.some((other) => other.name === model.name && other.id !== id)
    ? model.name + " · Sarvam"
    : model.name;
}

export function initialModel(
  config: { models: Model[]; default_model: string },
  saved: string | null,
) {
  return saved && config.models.some((entry) => entry.id === saved)
    ? saved
    : config.default_model;
}
