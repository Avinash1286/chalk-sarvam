import type { Config } from "./api";
import { modelLabel, providerLabel } from "./models";
import { SelectMenu } from "./SelectMenu";

export function ExplainerModel({
  config,
  model,
  onChange,
  disabled,
}: {
  config: Config;
  model: string;
  onChange: (id: string) => void;
  disabled: boolean;
}) {
  return (
    <SelectMenu
      label="Explainer model"
      menuHeading={[...new Set(config.models.map(providerLabel))].join(" · ")}
      value={model}
      options={config.models.map((entry) => ({
        value: entry.id,
        label: entry.name,
        selectedLabel: modelLabel(config.models, entry.id),
        description:
          providerLabel(entry) +
          (entry.id === config.default_model ? " · Default" : ""),
      }))}
      onChange={onChange}
      disabled={disabled || !config.models.length}
    />
  );
}
