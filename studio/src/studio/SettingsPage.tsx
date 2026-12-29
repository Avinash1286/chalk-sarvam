import { useState, type FormEvent } from "react";
import {
  Check,
  Settings2,
  ArrowLeft,
  Loader2,
  Image,
  Mic,
  Clapperboard,
} from "lucide-react";
import { request, type Preferences, type Config } from "./api";
import { SelectMenu } from "./SelectMenu";
import { ExplainerModel } from "./ExplainerModel";
import "./settings.css";

const sections = [
  { id: "director", label: "Director", icon: Clapperboard },
  { id: "images", label: "Scene images", icon: Image },
  { id: "narration", label: "Narration", icon: Mic },
] as const;
type Section = (typeof sections)[number]["id"];
const voices = (c: Config, language: string) =>
  c.voices.filter((v) => v.language === language);
export const languageLabel = ({
  name,
  native_name,
}: Config["languages"][number]) =>
  name === native_name ? name : name + " · " + native_name;
export function changePreference<K extends keyof Preferences>(
  config: Config,
  prev: Preferences,
  key: K,
  value: Preferences[K],
) {
  if (key === "language" && value !== prev.language) {
    const language = config.languages.find((item) => item.code === value);
    if (language)
      return {
        ...prev,
        language: language.code,
        voice: language.default_voice,
      };
  }
  return { ...prev, [key]: value };
}
const qualityLabel = (s: string) => (s === "medium" ? "Standard" : "High");
export const lengthLabel = (n: number) =>
  n % 60 ? n + " sec" : n / 60 + " min";
export function unavailable(c: Config, p: Preferences) {
  if (
    (p.model !== undefined && !c.models.some((m) => m.id === p.model)) ||
    !c.languages.some((item) => item.code === p.language) ||
    !voices(c, p.language).some((v) => v.id === p.voice) ||
    !c.qualities.includes(p.quality) ||
    !c.paces.includes(p.pace) ||
    !c.durations.includes(p.seconds)
  )
    return "A selected option is unavailable. Review your settings.";
  return "";
}
type Update = <K extends keyof Preferences>(
  key: K,
  val: Preferences[K],
) => void;
function Choices({
  config,
  section,
  draft,
  update,
  modelLocked,
}: {
  config: Config;
  section: Section;
  draft: Preferences;
  update: Update;
  modelLocked: boolean;
}) {
  function field<
    K extends "seconds" | "quality" | "language" | "voice" | "pace",
  >(
    key: K,
    label: string,
    values: readonly (string | number)[],
    describe: (v: string) => string = String,
  ) {
    const options = values.map((v) => ({
      value: String(v),
      label: describe(String(v)),
    }));
    return (
      <div className="flex min-w-0 flex-col gap-2 text-xs">
        <span>{label}</span>
        {values.length === 1 && values[0] === draft[key] ? (
          <strong>{options[0].label}</strong>
        ) : (
          <SelectMenu
            label={label}
            value={String(draft[key])}
            options={options}
            onChange={(v) =>
              update(key, (key === "seconds" ? Number(v) : v) as Preferences[K])
            }
          />
        )}
      </div>
    );
  }
  if (section === "director")
    return (
      <>
        <div className="flex min-w-0 flex-col gap-2 text-xs">
          <span>Explainer model</span>
          <ExplainerModel
            config={config}
            model={draft.model ?? config.default_model}
            onChange={(id) => update("model", id)}
            disabled={modelLocked}
          />
        </div>
        {field("seconds", "Default duration", config.durations, (n) =>
          lengthLabel(+n),
        )}
      </>
    );
  if (section === "images")
    return (
      <>
        {field(
          "quality",
          "Pruna image quality",
          config.qualities,
          qualityLabel,
        )}
        <p className="text-xs">
          Pruna P-Image-2 · {draft.quality === "high" ? "Quality" : "Speed"}{" "}
          mode · Prompt enhancement on
        </p>
      </>
    );
  const catalog = voices(config, draft.language);
  return (
    <>
      {field(
        "language",
        "Lesson language",
        config.languages.map((item) => item.code),
        (code) =>
          languageLabel(config.languages.find((item) => item.code === code)!),
      )}
      {field(
        "voice",
        "Bulbul voice",
        catalog.map((v) => v.id),
        (id) => catalog.find((v) => v.id === id)!.name,
      )}
      {field("pace", "Narration pace", config.paces)}
    </>
  );
}
export function SettingsPage({
  config,
  modelLocked,
  settings,
  onSaved,
  onClose,
}: {
  config: Config;
  modelLocked: boolean;
  settings: Preferences;
  onSaved: (p: Preferences) => void;
  onClose: () => void;
}) {
  const [section, setSection] = useState<Section>("director"),
    [draft, setDraft] = useState(settings),
    [loading, setLoading] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const dirty = (Object.keys(settings) as (keyof Preferences)[]).some(
      (key) => draft[key] !== settings[key],
    ),
    validationIssue = unavailable(config, draft);
  const update: Update = (key, val) => {
    setNotice("");
    setDraft((prev) => changePreference(config, prev, key, val));
  };
  async function reloadSaved() {
    setLoading(true);
    try {
      const p = await request<Preferences>("settings");
      setDraft({ ...p, model: p.model ?? settings.model });
      onSaved(p);
      setError("");
    } catch {
      setError("Could not reload preferences.");
    } finally {
      setLoading(false);
    }
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !dirty || validationIssue) return;
    setBusy(true);
    setError("");
    try {
      const p = await request<Preferences>("settings", "PUT", draft);
      onSaved(p);
      setDraft(p);
      setNotice("Preferences saved.");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="wb-settings" aria-labelledby="settings-heading">
      <header className="wb-settings-header">
        <div>
          <div className="wb-settings-eyebrow">
            <Settings2 size={15} aria-hidden="true" /> YOUR WORKSPACE
          </div>
          <h1 id="settings-heading">Settings</h1>
          <p>Choose the defaults that bring your explanations to life.</p>
        </div>
        {onClose && (
          <button type="button" className="wb-settings-back" onClick={onClose}>
            <ArrowLeft size={16} aria-hidden="true" /> Back to studio
          </button>
        )}
      </header>
      <div className="wb-settings-layout">
        <nav className="wb-settings-nav" aria-label="Settings section">
          {sections.map(({ id, label, icon: Icon }) => (
            <button
              type="button"
              key={id}
              aria-current={section === id ? "page" : undefined}
              onClick={() => {
                setSection(id);
                setError("");
                setNotice("");
              }}
            >
              <Icon size={18} aria-hidden="true" />
              <span>{label}</span>
            </button>
          ))}
        </nav>
        <div className="wb-settings-content">
          {loading ? (
            <div className="wb-settings-loading" role="status">
              <Loader2
                size={18}
                className="wb-settings-spin"
                aria-hidden="true"
              />{" "}
              Loading settings…
            </div>
          ) : !draft || !settings ? (
            <div className="wb-settings-message" role="alert">
              <p>{error || "Settings are unavailable."}</p>
              <button
                type="button"
                className="wb-settings-secondary"
                onClick={reloadSaved}
              >
                Try again
              </button>
            </div>
          ) : (
            <form onSubmit={(event) => void submit(event)}>
              <div className="wb-settings-section-heading">
                <h2>{sections.find((s) => s.id === section)?.label}</h2>
              </div>
              <div className="wb-settings-card">
                <h3>
                  {section === "director"
                    ? "Lesson planning and direction"
                    : section === "images"
                      ? "Pruna P-Image-2"
                      : "Bulbul v4 Flash"}
                </h3>
                <div className="wb-settings-fields">
                  <Choices
                    section={section}
                    modelLocked={modelLocked || busy}
                    config={config}
                    draft={draft}
                    update={update}
                  />
                </div>
              </div>
              <footer className="wb-settings-save">
                <span>
                  {validationIssue ||
                    (dirty
                      ? "You have unsaved changes."
                      : "Defaults apply to new videos.")}
                </span>
                <button
                  type="submit"
                  className="wb-settings-primary"
                  disabled={busy || !dirty || Boolean(validationIssue)}
                >
                  {busy ? (
                    <Loader2
                      size={16}
                      className="wb-settings-spin"
                      aria-hidden="true"
                    />
                  ) : (
                    <Check size={16} aria-hidden="true" />
                  )}
                  Save preferences
                </button>
              </footer>
              {notice && (
                <p className="wb-settings-success" role="status">
                  {notice}
                </p>
              )}
              {error && (
                <div className="wb-settings-message" role="alert">
                  <p>{error}</p>
                  <button
                    type="button"
                    className="wb-settings-link"
                    disabled={busy}
                    onClick={reloadSaved}
                  >
                    Reload saved settings
                  </button>
                </div>
              )}
            </form>
          )}
        </div>
      </div>
    </section>
  );
}
