import { useEffect, useState, useRef } from "react";
import { ArrowLeft, Loader2, Plus, Trash2 } from "lucide-react";
import {
  ApiError,
  request,
  transientRead,
  watchProgress,
  detail,
  type Config,
  type JobRecord,
  type Preferences,
  type VideoJob,
} from "./api";
import { changePreference, unavailable } from "./SettingsPage";
import { preparePlayback, type SubmittedPlayback } from "./playback";
import type { KnowledgeCheck, Answer } from "./PathChecks";
import { PathCreator, PathLibrary, PathArtwork, planning } from "./PathLibrary";
import { PathStudy } from "./PathStudy";
import "@fontsource-variable/dm-sans";
import "./learning.css";
import "./paths.css";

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
export type PathDraft = Pick<LearningPath, "goal" | "language" | "level">;
type Props = {
  config: Config;
  defaults: Preferences;
  model: string;
  selected: string | null;
  initialChapter?: number;
  select: (id: string | null, chapter?: number) => void;
  open: (
    job: VideoJob,
    intent: SubmittedPlayback | null,
    chapter: number,
  ) => void;
  locked: boolean;
};

const url = (id: string) => "paths/" + encodeURIComponent(id);
type List = { items: LearningPath[]; cursor: string | null };

export function Paths({
  config,
  defaults,
  model,
  selected,
  initialChapter,
  select,
  open,
  locked,
}: Props) {
  const [creating, setCreating] = useState(false);
  const blank: PathDraft = {
    goal: "",
    language: defaults.language,
    level: "beginner",
  };
  const [draft, setDraft] = useState<PathDraft>(blank);
  // Editing a failed outline leaves an unsent new path intact.
  const [edit, setEdit] = useState<PathDraft>();
  const [seconds, setSeconds] = useState(defaults.seconds);
  const [list, setList] = useState<List>();
  const [current, setCurrent] = useState<LearningPath>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const remove = useRef<HTMLDialogElement>(null);
  const top = useRef<HTMLElement>(null);
  const version = useRef(0);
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
    let stale = false;
    top.current?.parentElement?.scrollTo({ top: 0 });
    setError("");
    setCurrent(undefined);
    setList(undefined);
    if (creating) return;
    async function read() {
      try {
        if (selected) {
          const result = await request<LearningPath>(url(selected));
          if (stale) return;
          setCurrent(result);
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
    };
  }, [selected, revision, creating]);
  // Re-read only pending work. A response from before a grade or a chapter
  // launch must not overwrite the newer state, even if it arrives last.
  useEffect(() => {
    if (creating || busy || error) return;
    const items = selected
      ? current?.id === selected
        ? [current]
        : []
      : (list?.items ?? []);
    const pending = items.filter(
      (p) =>
        planning(p) ||
        p.chapters.some(
          (c) => c.jobStatus === "queued" || c.jobStatus === "running",
        ),
    );
    if (!pending.length) return;
    const epoch = version.current;
    return watchProgress(
      selected && planning(items[0]) ? 1500 : 5000,
      async (read, signal) => {
        const updates = await Promise.allSettled(
          pending.map((p) => read<LearningPath>(url(p.id))),
        );
        if (signal.aborted || version.current !== epoch) return;
        const fresh = new Map<string, LearningPath>();
        for (const update of updates) {
          if (update.status === "fulfilled")
            fresh.set(update.value.id, update.value);
          else if (!transientRead(update.reason)) throw update.reason;
        }
        if (!fresh.size && updates[0].status === "rejected")
          throw updates[0].reason;
        if (selected) {
          if (!fresh.has(selected)) throw new Error("Unexpected path.");
          setCurrent(fresh.get(selected));
        } else {
          setList(
            (old) =>
              old && {
                ...old,
                items: old.items.map((p) => fresh.get(p.id) ?? p),
              },
          );
        }
      },
      () =>
        setError(
          selected
            ? "Couldn’t update this path. Refresh to see the latest changes."
            : "Couldn’t refresh your paths.",
        ),
    );
  }, [creating, busy, error, selected, current, list]);

  function action(run: () => Promise<void>) {
    if (gate.current) return;
    gate.current = true;
    version.current++;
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
    const { goal, language, level } = edit ?? draft;
    const data = { goal: goal.trim().normalize(), language, level };
    const body = JSON.stringify(data);
    if (intent.current?.body !== body)
      intent.current = { body, key: crypto.randomUUID() };
    const key = intent.current.key;
    action(async () => {
      const result = await request<{ id: string }>("paths", "POST", data, key);
      if (!active.current) return;
      intent.current = null;
      if (!edit) setDraft(blank);
      setEdit(undefined);
      setCreating(false);
      select(result.id);
    });
  }
  const path = current?.id === selected ? current : undefined;
  const prefs = changePreference(
    config,
    { ...defaults, seconds },
    "language",
    path?.language ?? defaults.language,
  );
  function lesson(path: LearningPath, i: number) {
    const { jobId } = path.chapters[i];
    if (
      gate.current ||
      (!jobId && (!canGenerate || unavailable(config, prefs)))
    )
      return;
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
      if (active.current) open(job, playback, i);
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
        if (active.current) open(job, playback, i);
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
  function back() {
    setEdit(undefined);
    setCreating(false);
    select(null);
  }
  function start(existing?: PathDraft) {
    setEdit(existing);
    setCreating(true);
    setError("");
  }
  const newPath = (
    <button
      className="learn-primary"
      disabled={!canGenerate || busy}
      onClick={() => start()}
    >
      <Plus size={17} /> New path
    </button>
  );
  const title = path?.title || path?.goal;
  return (
    <section
      className="learning paths"
      aria-label="Learning paths"
      ref={top}
      aria-busy={busy}
    >
      {selected || creating ? (
        <div className="path-breadcrumb">
          <button disabled={busy} onClick={back}>
            <ArrowLeft size={16} /> All paths
          </button>
          {path && (
            <button
              className="path-delete"
              disabled={busy}
              aria-label="Delete path"
              title="Delete path"
              onClick={() => remove.current?.showModal()}
            >
              <Trash2 size={16} />
            </button>
          )}
        </div>
      ) : (
        <header className="path-header">
          <h1>
            <span className="hidden md:inline">Learning paths</span>
            <span className="md:hidden">Your paths</span>
          </h1>
          {!!list?.items.length && newPath}
        </header>
      )}
      {!canGenerate && (
        <p className="path-notice">
          {locked
            ? "Finish your pending submission before starting another."
            : "Generation is currently disabled. You can still study saved lessons."}
        </p>
      )}
      {error && (
        <div role="alert" className="path-notice is-error">
          {error}
          <button
            className="learn-more"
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
        <PathCreator
          config={config}
          draft={edit ?? draft}
          change={edit ? setEdit : setDraft}
          editing={!!edit}
          disabled={!canGenerate || busy}
          busy={busy}
          add={add}
        />
      ) : !selected && list ? (
        <PathLibrary
          items={list.items}
          config={config}
          disabled={busy}
          select={select}
          newPath={newPath}
          showMore={
            list.cursor
              ? () =>
                  action(async () => {
                    const more = await request<List>(
                      "paths?cursor=" + encodeURIComponent(list.cursor!),
                    );
                    if (active.current)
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
              : undefined
          }
        />
      ) : path ? (
        <>
          {path.status === "ready" && path.chapters.length ? (
            <PathStudy
              key={path.id}
              path={path}
              initialChapter={initialChapter}
              config={config}
              busy={busy}
              canGenerate={canGenerate}
              seconds={seconds}
              setSeconds={setSeconds}
              unavailable={unavailable(config, prefs)}
              answer={answer}
              toggle={(i) => update(path, i)}
              lesson={(i) => lesson(path, i)}
              retry={(i, id, onError) => retryChapter(path, i, id, onError)}
              refresh={(i) => {
                select(path.id, i);
                refresh((n) => n + 1);
              }}
            />
          ) : (
            <div className="path-banner path-message">
              <div>
                <h1 dir="auto">{title}</h1>
                {planning(path) ? (
                  <p role="status">
                    <Loader2 size={18} className="animate-spin" /> Planning your
                    chapters… You can come back later.
                  </p>
                ) : (
                  <>
                    <p role="alert">
                      We couldn’t plan the chapters. No videos were generated.
                    </p>
                    <button
                      className="learn-more"
                      disabled={!canGenerate || busy}
                      onClick={() =>
                        start({
                          goal: path.goal,
                          language: path.language,
                          level: path.level,
                        })
                      }
                    >
                      Edit goal
                    </button>
                  </>
                )}
              </div>
              <PathArtwork />
            </div>
          )}
          <dialog
            className="learn-confirm"
            ref={remove}
            aria-labelledby="path-remove-title"
          >
            <h2 id="path-remove-title">Delete this path and its progress?</h2>
            <p>
              <strong dir="auto">{title}</strong>
            </p>
            <p>Your videos and flashcards will stay in your library.</p>
            <form method="dialog">
              <button className="learn-more">Cancel</button>
              <button
                type="button"
                className="learn-danger"
                disabled={busy}
                onClick={() => {
                  remove.current?.close();
                  action(async () => {
                    await request(url(path.id), "DELETE");
                    if (active.current) select(null);
                  });
                }}
              >
                Confirm deletion
              </button>
            </form>
          </dialog>
        </>
      ) : (
        !error && (
          <p role="status" className="path-loading">
            <Loader2 className="animate-spin" size={18} />
            Loading paths…
          </p>
        )
      )}
    </section>
  );
}
