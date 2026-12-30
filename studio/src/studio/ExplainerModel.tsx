import type { Config } from "./api";
import { explainerOptions } from "./models";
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
      menuHeading={`${config.models.length} ${config.models.length === 1 ? "model" : "models"} · Chalk AI recommendations`}
      value={model}
      options={explainerOptions(config.models, config.default_model)}
      onChange={onChange}
      disabled={disabled || !config.models.length}
    />
  );
}
