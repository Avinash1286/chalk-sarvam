import { useEffect, useState, useRef } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Circle,
  CircleCheck,
  Loader2,
  Plus,
  Route,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  request,
  detail,
  type Config,
  type JobRecord,
  type Preferences,
  type VideoJob,
} from "./api";
import {
  changePreference,
  languageLabel,
  lengthLabel,
  unavailable,
} from "./SettingsPage";
import { preparePlayback, type SubmittedPlayback } from "./playback";

import {
  Placement,
  ChapterChecks,
  type KnowledgeCheck,
  type Answer,
} from "./PathChecks";

type Level = "beginner" | "intermediate" | "advanced";
export type LearningPath = {
  id: string;
  goal: string;
  level: Level;
  language: string;
  status: "queued" | "running" | "ready" | "failed";
  title: string | null;
  createdAt: number;
  updatedAt: number;
  chapters: {
    title: string;
    objective: string;
    jobId: string | null;
    jobStatus?: JobRecord["status"];
    jobError?: JobRecord["error"];
    canRetry?: boolean;
    completed: boolean;
    diagnostic?: KnowledgeCheck;
    practice?: KnowledgeCheck;
  }[];
};
type Props = {
  config: Config;
  defaults: Preferences;
  model: string;
  selected: string | null;
  select: (id: string | null) => void;
  open: (job: VideoJob, intent: SubmittedPlayback | null) => void;
  locked: boolean;
};
const small = "text-sm text-muted-foreground leading-relaxed";
const button =
  "inline-flex items-center justify-center gap-2 rounded-xl border bg-card px-4 py-2.5 text-sm font-medium hover:bg-accent disabled:opacity-50 disabled:cursor-not-allowed";
const primary =
  button + " !bg-primary !text-primary-foreground hover:opacity-90";
const field = "mt-2 block w-full rounded-xl bg-card px-3 py-3 border text-base";
const url = (id: string) => "paths/" + encodeURIComponent(id);
const planning = (p: LearningPath) =>
  p.status === "queued" || p.status === "running";
type List = { items: LearningPath[]; cursor: string | null };

function ChapterFailure({
  chapter,
  disabled,
  retry,
  refresh,
}: {
  chapter: LearningPath["chapters"][number];
  disabled: boolean;
  retry: (jobId: string, onError: (message: string) => void) => void;
  refresh: () => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");
  const { jobId, jobStatus, jobError, canRetry } = chapter;
  if (!jobId || jobStatus !== "failed") return null;
  return (
    <div className="mt-4 space-y-3 rounded-xl border border-destructive/30 bg-destructive/5 p-4 text-sm">
      <p role="alert" className="font-medium text-destructive">
        {jobError === "plan_invalid"
          ? "The chapter plan failed validation before any scenes were created."
          : canRetry
            ? "Generation stopped before any scenes were created."
            : "Generation stopped. Open the lesson for details."}
      </p>
      {canRetry &&
        (error ? (
          <>
            <p role="alert">{error}</p>
            <button className={button} onClick={refresh}>
              Check chapter status
            </button>
          </>
        ) : confirm ? (
          <>
            <p>
              Retrying uses the original model and settings. This is a new paid
              request and may incur additional charges.
            </p>
            <div className="flex flex-wrap gap-2">
              <button
                className={button}
                disabled={disabled}
                onClick={() => setConfirm(false)}
              >
                Cancel
              </button>
              <button
                className={primary}
                disabled={disabled}
                onClick={() => retry(jobId, setError)}
              >
                Confirm paid retry
              </button>
            </div>
          </>
        ) : (
          <button
            className={button}
            disabled={disabled}
            onClick={() => setConfirm(true)}
          >
            Retry chapter
          </button>
        ))}
    </div>
  );
}

export function Paths({
  config,
  defaults,
  model,
  selected,
  select,
  open,
  locked,
}: Props) {
  const [creating, setCreating] = useState(false);
  const [goal, setGoal] = useState("");
  const [language, setLanguage] = useState(defaults.language);
  const [level, setLevel] = useState<Level>("beginner");
  const [seconds, setSeconds] = useState(defaults.seconds);
  const [list, setList] = useState<List>();
  const [current, setCurrent] = useState<LearningPath>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [revision, refresh] = useState(0);
  const active = useRef(false);
  const intent = useRef<{ body: string; key: string } | null>(null);
  const gate = useRef(false);
  const canGenerate = config.generation_enabled && !locked;
  useEffect(() => {
    active.current = true;
    return () => {
      active.current = false;
    };
  }, []);
  useEffect(() => {
    let stale = false,
      timer = 0;
    setError("");
    setConfirm(false);
    setCurrent(undefined);
    setList(undefined);
    if (creating) return;
    async function read() {
      try {
        if (selected) {
          const result = await request<LearningPath>(url(selected));
          if (stale) return;
          setCurrent(result);
          if (planning(result)) timer = window.setTimeout(read, 1500);
        } else {
          const data = await request<List>("paths");
          if (!stale) setList(data);
        }
      } catch {
        if (!stale)
          setError("Couldn’t load your learning paths. Please refresh.");
      }
    }
    void read();
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [selected, revision, creating]);
  function action(run: () => Promise<void>) {
    if (gate.current) return;
    gate.current = true;
    setBusy(true);
    setError("");
    void run()
      .catch((err) => {
        if (active.current)
          setError(
            err instanceof ApiError
              ? err.message
              : "Connection lost. Refresh to check what was saved.",
          );
      })
      .finally(() => {
        gate.current = false;
        if (active.current) setBusy(false);
      });
  }
  function add() {
    const data = { goal: goal.trim().normalize(), language, level };
    const body = JSON.stringify(data);
    if (intent.current?.body !== body)
      intent.current = { body, key: crypto.randomUUID() };
    const key = intent.current.key;
    action(async () => {
      const result = await request<{ id: string }>("paths", "POST", data, key);
      if (!active.current) return;
      intent.current = null;
      setGoal("");
      setCreating(false);
      select(result.id);
    });
  }
  const path = current?.id === selected ? current : undefined;
  const prefs = changePreference(
    config,
    { ...defaults, seconds },
    "language",
    path?.language ?? language,
  );
  function lesson(path: LearningPath, i: number) {
    const { jobId } = path.chapters[i];
    const key = crypto.randomUUID();
    const playback = jobId ? null : preparePlayback(key);
    action(async () => {
      const { revision: _, ...options } = prefs;
      const id =
        jobId ||
        (
          await request<{ id: string }>(
            url(path.id) + "/chapters/" + i + "/generate",
            "POST",
            { ...options, model },
            key,
          )
        ).id;
      const job = await detail(id);
      if (active.current) open(job, playback);
    });
  }
  function retryChapter(
    path: LearningPath,
    i: number,
    jobId: string,
    onError: (message: string) => void,
  ) {
    if (!canGenerate) return;
    action(async () => {
      // One replacement per failed job, even across tabs or a lost response.
      const key = "chapter-retry:" + jobId;
      const playback = preparePlayback(key);
      let accepted = false;
      try {
        const { id } = await request<{ id: string }>(
          url(path.id) + "/chapters/" + i + "/retry",
          "POST",
          { jobId },
          key,
        );
        accepted = true;
        const job = await detail(id);
        if (active.current) open(job, playback);
      } catch (err) {
        if (active.current)
          onError(
            accepted
              ? "The retry was accepted, but the lesson couldn’t be opened."
              : err instanceof ApiError && err.status < 500
                ? err.message
                : "We couldn’t confirm the retry. Check the chapter status before trying again.",
          );
      }
    });
  }
  function update(path: LearningPath, i: number) {
    action(async () => {
      const updated = await request<LearningPath>(
        url(path.id) + "/chapters/" + i,
        "PUT",
        { completed: !path.chapters[i].completed },
      );
      if (active.current) setCurrent(updated);
    });
  }
  const answer: Answer = (index, kind, choice) => {
    if (!path) return;
    action(async () => {
      const updated = await request<LearningPath>(
        url(path.id) + "/chapters/" + index + "/check",
        "PUT",
        { kind, choice },
      );
      if (active.current) setCurrent(updated);
    });
  };
  const done = path?.chapters.filter((c) => c.completed).length ?? 0;
  const next = path?.chapters.findIndex((c) => !c.completed) ?? -1;
  return (
    <section
      className="mx-auto w-full max-w-3xl px-4 py-7 sm:p-9"
      aria-label="Learning paths"
      aria-busy={busy}
    >
      {selected || creating ? (
        <button
          className={button}
          disabled={busy}
          onClick={() => {
            setCreating(false);
            select(null);
          }}
        >
          <ArrowLeft size={16} /> All paths
        </button>
      ) : (
        <header className="flex flex-wrap justify-between gap-4 items-center">
          <h1 className="text-2xl font-bold">Learning paths</h1>
          <button
            className={primary}
            disabled={!canGenerate || busy}
            onClick={() => setCreating(true)}
          >
            <Plus size={17} />
            New path
          </button>
        </header>
      )}
      {!canGenerate && (
        <p className={small + " mt-4"}>
          {locked
            ? "Finish your pending submission before starting another."
            : "Generation is currently disabled."}
        </p>
      )}
      {error && (
        <div
          role="alert"
          className="mt-4 flex items-center gap-3 text-sm text-destructive"
        >
          {error}
          <button
            className={button}
            disabled={busy}
            onClick={() => {
              setCreating(false);
              refresh((n) => n + 1);
            }}
          >
            Refresh
          </button>
        </div>
      )}
      {creating ? (
        <form
          className="mt-8 space-y-6"
          onSubmit={(e) => {
            e.preventDefault();
            if (canGenerate && goal.trim().length >= 3) add();
          }}
        >
          <h1 className="text-3xl font-semibold tracking-tight">
            What would you like to learn?
          </h1>
          <label className="block text-sm font-medium">
            Learning goal
            <textarea
              className={field + " resize-none"}
              rows={3}
              placeholder="I want to build my first machine learning model."
              minLength={3}
              maxLength={350}
              value={goal}
              required
              onChange={(e) => setGoal(e.target.value)}
              disabled={busy}
            />
          </label>
          <fieldset disabled={busy}>
            <legend className="text-sm font-medium">Your experience</legend>
            <div className="mt-2 grid gap-2 sm:grid-cols-3">
              {(["beginner", "intermediate", "advanced"] as const).map(
                (value, i) => (
                  <label
                    key={value}
                    className={
                      "rounded-xl border p-4 text-sm cursor-pointer focus-within:ring-2 " +
                      (level === value ? "border-primary bg-accent" : "bg-card")
                    }
                  >
                    <input
                      type="radio"
                      name="level"
                      className="sr-only"
                      value={value}
                      checked={level === value}
                      onChange={() => setLevel(value)}
                    />
                    <span className="flex justify-between font-medium capitalize">
                      {value}
                      {level === value && <Check size={16} />}
                    </span>
                    <span className="mt-2 block text-xs text-muted-foreground">
                      {
                        [
                          "Start with the basics",
                          "Connect what I know",
                          "Apply and refine my skills",
                        ][i]
                      }
                    </span>
                  </label>
                ),
              )}
            </div>
          </fieldset>
          <label className="block text-sm font-medium">
            Path language
            <select
              className={field}
              value={language}
              disabled={busy}
              onChange={(e) => setLanguage(e.target.value)}
            >
              {config.languages.map((l) => (
                <option value={l.code} key={l.code}>
                  {languageLabel(l)}
                </option>
              ))}
            </select>
          </label>
          <p className={small}>
            Sarvam will plan the chapters. You choose which videos to generate,
            one at a time.
          </p>
          <button
            className={primary}
            disabled={busy || !canGenerate || goal.trim().length < 3}
          >
            Plan my path <ArrowRight size={16} />
          </button>
        </form>
      ) : !selected && list ? (
        <>
          {!list.items.length && (
            <div className="mt-8 rounded-2xl border bg-card p-8 text-center">
              <Route className="mx-auto mb-5" size={32} />
              <h2 className="text-xl font-semibold">Start with a goal</h2>
              <p className={small + " mt-2"}>
                Create a path to break it into chapters you can revisit at your
                own pace.
              </p>
            </div>
          )}
          <div className="mt-7 grid gap-3">
            {list.items.map((item) => (
              <button
                key={item.id}
                className="flex min-w-0 items-center justify-between gap-4 rounded-2xl border bg-card p-5 text-left hover:bg-accent"
                onClick={() => select(item.id)}
                disabled={busy}
              >
                <span className="min-w-0 break-words">
                  <span className="block font-semibold">
                    {item.title || item.goal}
                  </span>
                  <span className={small + " capitalize"}>
                    {item.level} · {item.language} ·{" "}
                    {item.status === "ready"
                      ? item.chapters.filter((c) => c.completed).length +
                        " of " +
                        item.chapters.length +
                        " complete"
                      : item.status}
                  </span>
                </span>
                <ArrowRight className="shrink-0" size={18} />
              </button>
            ))}
          </div>
          {list.cursor && (
            <button
              className={button + " mt-4"}
              disabled={busy}
              onClick={() =>
                action(async () => {
                  const more = await request<List>(
                    "paths?cursor=" + encodeURIComponent(list.cursor!),
                  );
                  setList({
                    items: [
                      ...new Map(
                        [...list.items, ...more.items].map((item) => [
                          item.id,
                          item,
                        ]),
                      ).values(),
                    ],
                    cursor: more.cursor,
                  });
                })
              }
            >
              Show more
            </button>
          )}
        </>
      ) : path ? (
        <>
          <p className="mt-8 text-sm text-muted-foreground capitalize">
            {path.level} ·{" "}
            {config.languages.find((l) => l.code === path.language)?.name ||
              path.language}
          </p>
          <h1 className="mt-2 break-words text-3xl font-semibold tracking-tight">
            {path.title || path.goal}
          </h1>
          {path.title && path.title !== path.goal && (
            <p className={small + " mt-2 break-words"}>{path.goal}</p>
          )}
          {path.status === "failed" ? (
            <p role="alert" className="mt-6">
              The curriculum could not be created. No videos were generated.
            </p>
          ) : planning(path) ? (
            <p role="status" className="mt-6 flex items-center gap-2">
              <Loader2 className="animate-spin" size={18} />
              Planning your chapters… You can come back later.
            </p>
          ) : (
            <>
              <Placement
                key={path.id}
                path={path}
                locked={busy}
                answer={answer}
              />
              <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
                <p role="status" className="text-sm font-medium">
                  {done} of {path.chapters.length} complete
                  {next < 0 ? " · Path complete" : ""}
                </p>
                <label className="text-sm">
                  Video length{" "}
                  <select
                    className="rounded-lg border bg-card px-2 py-2"
                    disabled={busy}
                    onChange={(e) => setSeconds(Number(e.target.value))}
                    value={seconds}
                  >
                    {config.durations.map((n) => (
                      <option value={n} key={n}>
                        {lengthLabel(n)}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <progress
                className="mt-2 mb-6 h-1.5 w-full accent-emerald-600"
                aria-label="Chapters completed"
                value={done}
                max={path.chapters.length}
              />
              {unavailable(config, prefs) && (
                <p role="alert">{unavailable(config, prefs)}</p>
              )}
              <ol className="space-y-4">
                {path.chapters.map((c, i) => (
                  <li
                    key={i}
                    id={"chapter-" + i}
                    className={
                      "rounded-2xl border bg-card p-5 " +
                      (i === next ? "border-primary" : "")
                    }
                  >
                    <p className="mb-1 text-xs font-medium text-muted-foreground">
                      Chapter {i + 1}
                      {i === next
                        ? " · Up next"
                        : c.completed
                          ? " · Complete"
                          : ""}
                    </p>
                    <h2 className="text-lg font-semibold break-words">
                      {c.title}
                    </h2>
                    <p className={small + " mt-1 break-words"}>{c.objective}</p>
                    <ChapterChecks
                      path={path}
                      locked={busy}
                      answer={answer}
                      index={i}
                    />
                    <ChapterFailure
                      key={c.jobId}
                      chapter={c}
                      disabled={!canGenerate || busy}
                      retry={(jobId, onError) =>
                        retryChapter(path, i, jobId, onError)
                      }
                      refresh={() => refresh((n) => n + 1)}
                    />
                    <div className="mt-4 flex flex-wrap gap-2">
                      <button
                        className={i === next ? primary : button}
                        disabled={
                          busy ||
                          (!c.jobId &&
                            (!canGenerate || !!unavailable(config, prefs)))
                        }
                        onClick={() => lesson(path, i)}
                      >
                        {c.jobId ? "Open lesson" : "Generate video"}{" "}
                        <ArrowRight size={15} />
                      </button>
                      <button
                        className={button}
                        disabled={busy}
                        onClick={() => update(path, i)}
                      >
                        {c.completed ? (
                          <CircleCheck size={16} />
                        ) : (
                          <Circle size={16} />
                        )}
                        {c.completed ? "Mark incomplete" : "Mark complete"}
                      </button>
                    </div>
                  </li>
                ))}
              </ol>
            </>
          )}
          <div className="mt-9 flex items-center gap-3 flex-wrap">
            {confirm ? (
              <>
                <p className={small}>
                  Delete this path and its progress? Your videos will stay in
                  the gallery.
                </p>
                <button
                  className={button}
                  disabled={busy}
                  onClick={() => setConfirm(false)}
                >
                  Cancel
                </button>
                <button
                  className={button + " text-destructive"}
                  disabled={busy}
                  onClick={() =>
                    action(async () => {
                      await request(url(path.id), "DELETE");
                      if (active.current) select(null);
                    })
                  }
                >
                  Confirm deletion
                </button>
              </>
            ) : (
              <button
                className={button}
                disabled={busy}
                onClick={() => setConfirm(true)}
              >
                <Trash2 size={15} />
                Delete path
              </button>
            )}
          </div>
        </>
      ) : (
        !error && (
          <p role="status" className={small + " mt-4"}>
            Loading paths…
          </p>
        )
      )}
    </section>
  );
}
