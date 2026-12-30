export type Model = {
  id: string;
  name: string;
  // Earlier Studio gateways only offered Sarvam and omitted this field.
  provider?: "sarvam" | "cerebras";
};

export function providerLabel(model: Model) {
  return model.provider === "cerebras" ? "Cerebras" : "Sarvam Token Factory";
}

// This ranking is for lesson authoring only. Match provider IDs so the two
// Qwen deployments never inherit each other's labels or saved selections.
const preferredSarvam = ["deepseekv4.1-flash-1017-interactive", "qwen38-27b"];

export function explainerOptions(models: Model[], defaultModel: string) {
  function rank(model: Model) {
    if (model.provider === "cerebras") return preferredSarvam.length;
    const index = preferredSarvam.indexOf(model.id);
    return index === -1 ? preferredSarvam.length + 1 : index;
  }
  return [...models]
    .sort((a, b) => rank(a) - rank(b))
    .map((entry) => ({
      value: entry.id,
      label: entry.name,
      selectedLabel: modelLabel(models, entry.id),
      description:
        providerLabel(entry) + (entry.id === defaultModel ? " · Default" : ""),
      badge:
        entry.provider === "cerebras"
          ? undefined
          : preferredSarvam.includes(entry.id)
            ? { label: "Reliable", tone: "positive" as const }
            : { label: "May be less reliable", tone: "caution" as const },
    }));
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
