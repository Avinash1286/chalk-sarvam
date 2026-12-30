import { useRef, type ReactNode } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Flag,
  Languages,
  Loader2,
  Route,
  Sparkles,
} from "lucide-react";
import { SelectMenu } from "./SelectMenu";
import type { Config } from "./api";
import type { LearningPath, PathDraft } from "./Paths";
import { needsReview, suggestedChapter } from "./revision";

export const planning = (p: LearningPath) =>
  p.status === "queued" || p.status === "running";
export const languageName = (config: Config, code: string) =>
  config.languages.find((l) => l.code === code)?.name ?? code;

export function PathArtwork() {
  return (
    <svg
      className="path-art"
      viewBox="0 0 306 196"
      aria-hidden="true"
      fill="none"
      stroke="#222947"
      strokeWidth="3.4"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <g transform="rotate(-6 150 104)">
        <path
          stroke="none"
          fill="#dedaf7"
          d="M23 153 99 175 159 164 211 182 282 146 195 130Z"
        />
        <path
          fill="white"
          d="M27 142 64 58 121 74 185 53 233 69 275 154 205 138 120 163Z"
        />
        <path fill="#e8e5ff" d="M121 74 185 53 205 138 120 163Z" />
        <path
          stroke="#9b90e9"
          strokeWidth="2.5"
          d="M63 86 95 94 88 117 109 124 M220 89 228 111 248 116 M136 147 137 129 170 119"
        />
        <path
          stroke="#6051c9"
          strokeDasharray="4 8"
          strokeWidth="4"
          d="M76 130 C112 148 114 88 149 96 S164 138 195 114 Q212 102 202 79"
        />
        <ellipse fill="#b9afff" cx="76" cy="132" rx="10" ry="4" />
        <path
          fill="#a396ff"
          d="M76 128C69 119 49 100 49 83a27 27 0 1 1 54 0c0 17-19 36-27 45Z"
        />
        <circle fill="white" cx="76" cy="83" r="10" />
        <path d="M204 82 194 20" />
        <path
          fill="#ffca53"
          d="M195 22 Q208 13 225 23 T260 23 L247 41 261 54 Q245 62 227 53 T200 54Z"
        />
        <circle fill="#fff" cx="148" cy="96" r="13" />
        <path stroke="#117161" d="m143 96 4 4 7-8" />
      </g>
      <path
        fill="#ffd26a"
        d="M120 22q2 15 14 16-13 1-14 16-2-15-14-16 13-1 14-16Z"
      />
      <path
        stroke="#7466df"
        d="m21 74 9 2m-5-21 10 8m4-19 5 12m224 26 7-8m2 20 11-3"
      />
    </svg>
  );
}

function Metadata({ path, config }: { path: LearningPath; config: Config }) {
  return (
    <span className="path-meta">
      <span>{path.level}</span>
      <span>{languageName(config, path.language)}</span>
    </span>
  );
}
function PathCard({
  path,
  config,
  featured,
  disabled,
  choose,
}: {
  path: LearningPath;
  config: Config;
  featured: boolean;
  disabled: boolean;
  choose: () => void;
}) {
  const { chapters, goal, title } = path;
  const next = suggestedChapter(chapters);
  const done = chapters.filter((c) => c.completed).length;
  const complete = chapters.length > 0 && done === chapters.length;
  const failed = path.status === "failed";
  const started =
    done > 0 ||
    chapters.some(
      (c) =>
        c.jobId ||
        c.diagnostic?.choice !== undefined ||
        c.practice?.choice !== undefined,
    );
  const Icon = planning(path)
    ? Loader2
    : failed
      ? CircleAlert
      : complete
        ? CheckCircle2
        : Route;
  const label = planning(path)
    ? "Planning chapters"
    : failed
      ? "Planning stopped"
      : complete
        ? "Completed"
        : started
          ? "In progress"
          : "Ready to start";
  return (
    <button
      type="button"
      className={featured ? "path-banner path-feature" : "path-tile"}
      disabled={disabled}
      onClick={choose}
      data-tone={
        complete ? "mint" : failed ? "rose" : planning(path) ? "gold" : "iris"
      }
    >
      <span className="path-summary">
        <span className="path-tag">
          <Icon size={17} className={planning(path) ? "animate-spin" : ""} />
          {featured
            ? started
              ? "Continue learning"
              : "Start learning"
            : label}
        </span>
        <strong dir="auto">{title || goal}</strong>
        <Metadata path={path} config={config} />
        {chapters.length > 0 && (
          <span className="path-meter">
            <progress value={done} max={chapters.length} />
            <span>
              {done} of {chapters.length} complete
            </span>
          </span>
        )}
        {next >= 0 && (
          <span className="path-upcoming">
            {needsReview(chapters[next]) ? "Revisit" : "Next"} ·{" "}
            <bdi>{chapters[next].title}</bdi>
          </span>
        )}
        {featured && (
          <span className="learn-primary">
            {started ? "Continue path" : "Start path"}
            <ArrowRight size={17} />
          </span>
        )}
      </span>
      {featured ? <PathArtwork /> : <ChevronRight size={18} />}
    </button>
  );
}

export function PathLibrary({
  items,
  select,
  config,
  disabled,
  showMore,
  newPath,
}: {
  items: LearningPath[];
  select: (id: string, index?: number) => void;
  config: Config;
  disabled: boolean;
  showMore?: () => void;
  newPath: ReactNode;
}) {
  const featured = items
    .filter((p) => p.status === "ready" && p.chapters.some((c) => !c.completed))
    .sort((a, b) => b.updatedAt - a.updatedAt)[0];
  const rest = items.filter((p) => p !== featured);
  if (!items.length)
    return (
      <div className="path-banner path-empty">
        <div>
          <h2>Start with a goal</h2>
          <p>
            Turn a skill you want to learn into short chapters. Watch a lesson,
            try a question and pick up where you left off.
          </p>
          {newPath}
        </div>
        <PathArtwork />
      </div>
    );
  const tile = (p: LearningPath) => (
    <PathCard
      key={p.id}
      path={p}
      config={config}
      disabled={disabled}
      featured={p === featured}
      choose={() => select(p.id)}
    />
  );
  return (
    <>
      {featured && tile(featured)}
      {!!rest.length && (
        <div className="path-shelf">
          {featured && <h2>Other paths</h2>}
          <div className="path-grid">{rest.map(tile)}</div>
        </div>
      )}
      {featured && rest.length === 0 && (
        <div className="path-shelf">
          <h2>Chapters</h2>
          <ol className="path-shortcuts">
            {featured.chapters.map((c, i) => (
              <li key={i}>
                <button
                  disabled={disabled}
                  onClick={() => select(featured.id, i)}
                >
                  <span className="path-step" data-done={c.completed}>
                    {c.completed ? <Check size={16} /> : i + 1}
                  </span>
                  <bdi>{c.title}</bdi>
                  <ChevronRight size={16} />
                </button>
              </li>
            ))}
          </ol>
        </div>
      )}
      {showMore && (
        <button
          className="learn-more path-more"
          disabled={disabled}
          onClick={showMore}
        >
          Show more
        </button>
      )}
    </>
  );
}

const levels = [
  ["beginner", "Start with the basics"],
  ["intermediate", "Build on what I know"],
  ["advanced", "Apply my skills"],
] as const;
const ideas = [
  ["Neural networks", "How does a neural network recognize handwriting?"],
  ["Guitar", "Learn to play my first three chords on a guitar."],
  ["Photography", "How do I take sharper photos in low light?"],
];
export function PathCreator({
  config,
  draft,
  change,
  editing,
  disabled,
  busy,
  add,
}: {
  config: Config;
  draft: PathDraft;
  change: (draft: PathDraft) => void;
  editing: boolean;
  disabled: boolean;
  busy: boolean;
  add: () => void;
}) {
  const input = useRef<HTMLTextAreaElement>(null);
  const { goal, language, level } = draft;
  const valid = [...goal.trim().normalize()].length >= 3;
  return (
    <form
      className="path-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid && !disabled) add();
      }}
    >
      <header>
        <span className="path-tag">
          <Flag size={16} /> {editing ? "Edit goal" : "New path"}
        </span>
        <h1>What would you like to learn?</h1>
      </header>
      <div className="path-form-card">
        <label htmlFor="path-goal">Learning goal</label>
        <div className="path-goal">
          <textarea
            ref={input}
            id="path-goal"
            rows={3}
            placeholder="I want to understand how a camera captures light…"
            dir="auto"
            minLength={3}
            maxLength={350}
            required
            value={goal}
            onChange={(e) => change({ ...draft, goal: e.target.value })}
            disabled={busy}
          />
          <small aria-hidden>{goal.length} / 350</small>
        </div>
        {!goal.trim() && (
          <div className="path-ideas">
            <Sparkles size={15} aria-hidden="true" />
            {ideas.map(([label, idea]) => (
              <button
                type="button"
                key={label}
                onClick={() => {
                  change({ ...draft, goal: idea });
                  input.current?.focus();
                }}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        <fieldset disabled={busy}>
          <legend>Your experience</legend>
          <div className="path-levels">
            {levels.map(([name, note], i) => (
              <label key={name}>
                <input
                  type="radio"
                  className="sr-only"
                  name="level"
                  value={name}
                  onChange={() => change({ ...draft, level: name })}
                  checked={level === name}
                />
                <span className="path-level-title">
                  <span className="path-bars" aria-hidden>
                    {[0, 1, 2].map((n) => (
                      <i key={n} data-active={n <= i} />
                    ))}
                  </span>
                  {name}
                </span>
                <small>{note}</small>
                {level === name && (
                  <span className="path-tick">
                    <Check size={12} strokeWidth={3} />
                  </span>
                )}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="path-language">
          <span>Path language</span>
          <SelectMenu
            label="Path language"
            value={language}
            disabled={busy}
            onChange={(language) => change({ ...draft, language })}
            options={config.languages.map((l) => ({
              value: l.code,
              label: l.name,
              description: l.name === l.native_name ? undefined : l.native_name,
              lang: l.code,
            }))}
            pill={{ icon: Languages, width: 240, title: "Path language" }}
          />
        </div>
        <footer>
          <p>Plan the chapters now. Choose which videos to generate later.</p>
          <button
            type="submit"
            disabled={disabled || !valid}
            className="learn-primary"
          >
            {busy ? "Planning…" : "Plan my path"}
            <ArrowRight size={17} />
          </button>
        </footer>
      </div>
    </form>
  );
}
