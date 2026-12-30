import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  Bookmark,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  FileText,
  GraduationCap,
  Layers,
  ListOrdered,
  Network,
  Plus,
  Sparkles,
  X,
  type LucideIcon,
} from "lucide-react";
import { Coach, type CoachLanguage } from "./Coach";
import { ApiError, request, type VideoJob } from "./api";
import { clock } from "./live/moment";
import { useMemory } from "./Memory";
import { loadProgress } from "./progressData";
import {
  activityNames,
  pathProgress,
  prioritize,
  weak,
  type Card,
  type Grade,
} from "./revision";
import { afterReview, reviewSession, type Rating } from "./reviewSession";
import { ReviewCard, stamp } from "./ReviewCard";
import { SelectMenu } from "./SelectMenu";
import "@fontsource-variable/dm-sans";
import "./learning.css";

type Snapshot = Awaited<ReturnType<typeof loadProgress>>;
type Props = {
  draftLesson?: (topic: string, language: string) => void;
  voiceLanguage?: CoachLanguage;
  jobs: VideoJob[];
  openPath: (id: string | null) => void;
  tutorEnabled?: boolean;
  openLesson: (job: string, atMs: number, mode?: "ask" | "teach") => void;
};
const icons: Record<Card["kind"], LucideIcon> = {
  scene: Layers,
  doubt: Bookmark,
  practice: FileText,
  teachback: GraduationCap,
  identify: CircleHelp,
  match: Network,
  sequence: ListOrdered,
  predict: Sparkles,
};
const filters = [
  "Due now",
  "Needs practice",
  "Saved doubts",
  "All cards",
] as const;
type Filter = (typeof filters)[number];

export function Progress({ jobs, openLesson, openPath, ...coach }: Props) {
  const { settled, save } = useMemory();
  const [data, setData] = useState<Snapshot>();
  const [selection, select] = useState<string>();
  const [filter, filterBy] = useState<Filter>("Due now");
  const [lesson, chooseLesson] = useState("");
  const [ratings, rate] = useState<Rating[]>([]);
  const [focus, setFocus] = useState(false);
  const [adding, setAdding] = useState(false);
  const [message, notify] = useState("");
  const [error, setError] = useState("");
  const [tick, update] = useState(Date.now);
  const [reload, refresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const desk = useRef<HTMLElement>(null);
  const mentor = useRef<HTMLDivElement>(null);
  const moveFocus = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void settled()
      .then(async () => {
        if (signal.aborted) return;
        const snapshot = await loadProgress(signal);
        if (!signal.aborted) {
          update(Date.now());
          setData(snapshot);
          setError("");
        }
      })
      .catch(() => {
        if (!signal.aborted) setError("Couldn’t load your progress.");
      });
    const timer = window.setInterval(() => update(Date.now()), 15000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [reload, settled]);
  const now = tick + (data?.offset ?? 0);
  const library = new Map(jobs.map((j) => [j.id, j]));
  const cards = prioritize(
    data?.cards.filter((c) => library.has(c.job)) ?? [],
    now,
  );
  const title = (card: Card) =>
    library.get(card.job)?.title ||
    library.get(card.job)?.topic ||
    "Saved lesson";
  const lessons = new Map(cards.map((c) => [c.job, title(c)]));
  const scope = lessons.has(lesson) ? lesson : "";
  const deck = scope ? cards.filter((c) => c.job === scope) : cards;
  const groups: Record<Filter, Card[]> = {
    "Due now": deck.filter((c) => c.due <= now),
    "Needs practice": deck.filter(weak),
    "Saved doubts": deck.filter((c) => c.kind === "doubt"),
    "All cards": deck,
  };
  const { left, index, current, done, total, known } = reviewSession(
    deck,
    groups[filter],
    ratings,
    now,
    selection,
  );
  const ready = jobs.filter((j) => j.status === "ready");
  const expanded = focus && !!current;
  useEffect(() => {
    if (current && !busy && selection !== current.id) select(current.id);
    if (moveFocus.current && !busy && desk.current) {
      moveFocus.current = false;
      const view = desk.current;
      view.focus({ preventScroll: true });
      if (view.getBoundingClientRect().top < 0)
        view.scrollIntoView({ block: "start" });
    }
  }, [current?.id, selection, busy, done, adding]);
  useEffect(() => {
    if (!current || adding) return;
    const onKey = (event: KeyboardEvent) => {
      const root = desk.current;
      if (
        !root ||
        busy ||
        event.defaultPrevented ||
        event.altKey ||
        event.metaKey ||
        event.ctrlKey ||
        event.isComposing ||
        document.querySelector("dialog[open]")
      )
        return;
      if (event.key === "Escape" && expanded) {
        setFocus(false);
        return;
      }
      if (event.target !== document.body && event.target !== root) return;
      const rect = root.querySelector(".learn-stack")?.getBoundingClientRect();
      if (!rect || rect.bottom <= 0 || rect.top >= window.innerHeight) return;
      if (event.code === "Space") {
        event.preventDefault();
        if (!event.repeat)
          root.querySelector<HTMLButtonElement>(".learn-flip-surface")?.click();
      } else if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        root
          .querySelector<HTMLButtonElement>(
            event.key === "ArrowLeft"
              ? ".learn-arrow:first-child"
              : ".learn-arrow:last-child",
          )
          ?.click();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [!!current, adding, expanded, busy]);
  function reset(next: Filter, job = scope) {
    select(undefined);
    chooseLesson(job);
    filterBy(next);
    rate([]);
    notify("");
    setFocus(false);
    setAdding(false);
  }
  function go(card: Card) {
    select(card.id);
    notify("");
    moveFocus.current = true;
  }
  async function add(job: string) {
    if (busy) return;
    setBusy(true);
    try {
      if (await save(job, { kind: "scene" })) {
        const snapshot = await loadProgress(new AbortController().signal);
        setData(snapshot);
        update(Date.now());
        reset("All cards", job);
        moveFocus.current = true;
      }
    } catch {
      setError("Couldn’t load your new cards. Refresh to check your deck.");
    } finally {
      setBusy(false);
    }
  }
  async function change(card: Card, grade?: Grade) {
    if (busy || error) return;
    setBusy(true);
    notify("");
    try {
      const path = "revision/" + encodeURIComponent(card.id);
      const next = grade
        ? await request<Card>(
            path,
            "PUT",
            { attempts: card.attempts, result: grade },
            crypto.randomUUID(),
          )
        : await request(path, "DELETE").then(() => null);
      setData(
        (old) =>
          old && {
            ...old,
            cards: old.cards.flatMap((c) =>
              c.id !== card.id ? [c] : next ? [next] : [],
            ),
          },
      );
      if (next && grade)
        rate((old) => [
          ...old.filter((r) => r.id !== card.id),
          { id: card.id, result: grade, due: next.due },
        ]);
      notify(
        next
          ? "Next review " + stamp(next.due) + "."
          : "Card removed from My learning.",
      );
      update(Date.now());
      select(afterReview(left, card.id));
      moveFocus.current = true;
      if (left.length === 1) setFocus(false);
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 409
          ? "Your progress changed in another tab. Refresh before grading."
          : "Couldn’t confirm your change. Refresh to check the saved result.",
      );
    } finally {
      setBusy(false);
    }
  }
  const retry = error && (
    <div className="learn-error" role="alert">
      {error}{" "}
      <button type="button" onClick={() => refresh((n) => n + 1)}>
        Refresh
      </button>
    </div>
  );
  if (!data)
    return (
      <div className="learning">
        {retry || <p role="status">Loading your progress…</p>}
      </div>
    );
  const job = current && library.get(current.job);
  function revisit() {
    const cut = job?.sceneEnds[current.scene - 2] ?? 0;
    openLesson(
      current.job,
      current.kind === "scene" ? Math.ceil(cut * 25 - 1e-8) * 40 : current.atMs,
    );
  }
  const locked = busy || !!error;
  const showAdd = adding || !cards.length;
  const paths = data.paths;
  const history = cards
    .flatMap((card) => card.recent.map((event) => ({ ...event, card })))
    .sort((a, b) => b.time - a.time)
    .slice(0, 8);
  const chapters = paths.flatMap((p) => p.chapters);
  const completed = chapters.filter((c) => c.completed).length;
  return (
    <div className={"learning" + (expanded ? " is-focused" : "")}>
      <header className="learn-header">
        <h1>My learning</h1>
        <div>
          <button
            type="button"
            className="learn-more learn-coach-link"
            title="Learning coach"
            onClick={() => {
              const el = mentor.current;
              el?.scrollIntoView({
                block: "start",
                behavior: matchMedia("(prefers-reduced-motion: reduce)").matches
                  ? "instant"
                  : "smooth",
              });
              el?.querySelector("textarea")?.focus({ preventScroll: true });
            }}
          >
            <Sparkles size={16} />
            Learning coach
          </button>
          {!!cards.length && !!ready.length && (
            <button
              type="button"
              className="learn-primary"
              disabled={locked}
              aria-expanded={adding}
              onClick={() => setAdding(!adding)}
            >
              {adding ? <X size={17} /> : <Plus size={17} />}
              {adding ? "Close" : "Add cards"}
            </button>
          )}
        </div>
      </header>
      {retry}
      <section
        aria-label="Revision"
        ref={desk}
        tabIndex={-1}
        className="learn-desk"
      >
        {!showAdd && (
          <div className="learn-filters">
            <div role="group" aria-label="Choose review cards">
              {filters.map((label) => (
                <button
                  type="button"
                  key={label}
                  disabled={busy}
                  aria-pressed={filter === label}
                  onClick={() => reset(label)}
                >
                  {label} <span>{groups[label].length}</span>
                </button>
              ))}
            </div>
            {lessons.size > 1 && (
              <SelectMenu
                label="Filter by lesson"
                value={scope}
                options={[
                  { value: "", label: "All lessons" },
                  ...Array.from(lessons, ([value, label]) => ({
                    value,
                    label,
                  })),
                ]}
                onChange={(id) => reset(filter, id)}
                disabled={busy}
                pill={{
                  icon: BookOpen,
                  width: 294,
                  title: lessons.get(scope) || "All lessons",
                }}
              />
            )}
          </div>
        )}
        {expanded && (
          <div className="learn-focus-count">
            <span>Flashcards</span>
            <progress value={done} max={total} aria-label="Review progress" />
            <span>
              {done} / {total} done
            </span>
          </div>
        )}
        {showAdd ? (
          <AddCards
            jobs={ready}
            openPath={() => openPath(null)}
            disabled={locked}
            onAdd={add}
          />
        ) : current ? (
          <div className="learn-layout">
            <ReviewCard
              key={current.id + ":" + current.attempts}
              card={current}
              title={title(current)}
              source={job?.download_url}
              now={now}
              busy={locked}
              revisit={job?.preview_url ? revisit : undefined}
              change={(grade) => void change(current, grade)}
              focus={expanded}
              toggleFocus={() => {
                setFocus(!expanded);
                desk.current?.scrollIntoView({ block: "start" });
              }}
              prev={index > 0 ? () => go(left[index - 1]) : undefined}
              next={
                index + 1 < left.length ? () => go(left[index + 1]) : undefined
              }
            />
            <aside className="learn-queue" aria-label="Review queue">
              <div className="learn-queue-head">
                <h2>Review queue</h2>
                <span>
                  {done} / {total} done
                </span>
              </div>
              <progress value={done} max={total} aria-label="Cards reviewed" />
              <div className="learn-list scrollbar-thin">
                {left.map((card, i) => {
                  const Icon = icons[card.kind];
                  return (
                    <button
                      type="button"
                      className="learn-row"
                      key={card.id}
                      disabled={busy}
                      aria-pressed={card.id === current.id}
                      onClick={() => go(card)}
                    >
                      <span className={"learn-symbol is-" + card.kind}>
                        <Icon size={17} />
                      </span>
                      <span className="learn-row-text">
                        <strong dir="auto">{title(card)}</strong>
                        <small>
                          {activityNames[card.kind]} · {clock(card.atMs / 1000)}
                        </small>
                      </span>
                      {i === index && <ChevronRight size={16} />}
                    </button>
                  );
                })}
              </div>
            </aside>
          </div>
        ) : (
          <div className="learn-finish">
            <CheckCircle2 size={38} />
            <h2>
              {done
                ? "Review complete"
                : filter === "Due now"
                  ? "You’re caught up"
                  : filter === "Saved doubts"
                    ? "No saved doubts"
                    : "Nothing to practice here"}
            </h2>
            <p>
              {done
                ? done +
                  " reviewed · " +
                  known +
                  " remembered · " +
                  (done - known) +
                  " to revisit"
                : filter === "Due now"
                  ? "Your next card is due " + stamp(deck[0].due) + "."
                  : filter === "Saved doubts"
                    ? "Pause a lesson and choose Save this doubt to bookmark the drawing."
                    : "Cards you mark for another try will appear here."}
            </p>
            <button
              className="learn-primary"
              type="button"
              onClick={() => reset("All cards")}
            >
              {filter === "All cards" ? "Review again" : "Practice all cards"}
              <ArrowRight size={16} />
            </button>
          </div>
        )}
        <p role="status" className="learn-saved">
          {message}
        </p>
      </section>
      <div className="learn-bottom">
        <div className="learn-mentor" ref={mentor}>
          <Coach {...coach} openLesson={openLesson} openPath={openPath} />
        </div>
        <div className="learn-records">
          {!!paths.length && (
            <section className="learn-panel">
              <header>
                <h2>Learning paths</h2>
                <small>
                  {completed} / {chapters.length} chapters
                </small>
              </header>
              {paths.map((path) => {
                const { next, revisit, count, initial, practiced } =
                  pathProgress(path.chapters);
                const done = path.chapters.filter((c) => c.completed).length;
                return (
                  <button
                    type="button"
                    className="learn-path"
                    key={path.id}
                    onClick={() => openPath(path.id)}
                  >
                    <span>
                      <strong>{path.title || path.goal}</strong>
                      <small>
                        {revisit
                          ? "Revisit · " + revisit
                          : next
                            ? "Next up · " + next
                            : "Path complete"}
                      </small>
                      {count > 0 && (
                        <small>
                          Across {count} {count === 1 ? "chapter" : "chapters"},{" "}
                          {initial} correct on the first check and {practiced}{" "}
                          in practice
                        </small>
                      )}
                      {!!path.chapters.length && (
                        <progress
                          aria-label="Chapters complete"
                          value={done}
                          max={path.chapters.length}
                        />
                      )}
                    </span>
                    <small>
                      {done} / {path.chapters.length}
                    </small>
                    <ChevronRight size={16} />
                  </button>
                );
              })}
            </section>
          )}
          {!!history.length && (
            <section className="learn-panel">
              <header>
                <h2>Recent attempts</h2>
              </header>
              <ol>
                {history.map(({ card, time, grade, review }, i) => (
                  <li key={i}>
                    <span>
                      <strong>{title(card)}</strong>
                      <small>
                        {stamp(time)} · {activityNames[card.kind]}
                        {review && " · Flashcard"}
                      </small>
                    </span>
                    <span className={"learn-badge " + grade}>
                      {grade === "known"
                        ? review
                          ? "Recalled"
                          : "Correct"
                        : "Review again"}
                    </span>
                  </li>
                ))}
              </ol>
            </section>
          )}
        </div>
        {!!cards.length && (
          <details className="learn-privacy">
            <summary>What does Chalk remember?</summary>Chalk saves your
            progress and lesson timestamps. Tutor conversations and spoken
            answers stay out of the deck. Removing a card clears its review
            history.
          </details>
        )}
      </div>
    </div>
  );
}

function AddCards({
  jobs,
  onAdd,
  openPath,
  disabled,
}: {
  jobs: VideoJob[];
  onAdd: (id: string) => void;
  openPath: () => void;
  disabled: boolean;
}) {
  const [all, showAll] = useState(false);
  return (
    <div className="learn-add">
      <div className="learn-invite">
        <svg
          className="learn-art"
          width="180"
          height="124"
          viewBox="0 0 180 124"
          aria-hidden="true"
          fill="none"
          stroke="#29294a"
          strokeWidth="2.4"
          strokeLinejoin="round"
          strokeLinecap="round"
        >
          <g transform="rotate(-13 80 70)">
            <rect
              x="24"
              y="31"
              width="102"
              height="72"
              rx="11"
              fill="#a99bf6"
            />
            <path d="M34 45h62M34 55h42" />
          </g>
          <g transform="rotate(9 101 66)">
            <rect
              x="47"
              y="33"
              width="102"
              height="74"
              rx="12"
              fill="#272444"
            />
            <rect
              x="47"
              y="30"
              width="102"
              height="74"
              rx="12"
              fill="#fffefa"
            />
            <path d="M62 45h14M120 90h14" stroke="#b6acf3" strokeWidth="4" />
            <path
              d="M88 54c0-14 24-14 22 0-1 9-13 7-13 18m0 10v1"
              strokeWidth="6"
              stroke="#6451c5"
            />
          </g>
          <path
            d="m140 8 4 12 12 4-12 5-4 12-5-12-12-5 12-4ZM28 77l3 9 9 3-9 4-3 9-4-9-9-4 9-3Z"
            fill="#ffce59"
          />
          <path d="M20 27 10 19m22 0-3-12m125 73 13-3m-11 14 8 6" />
        </svg>
        <div>
          <h2>
            {jobs.length
              ? "Make flashcards from a lesson"
              : "Your first flashcards start with a lesson"}
          </h2>
          <p>
            {jobs.length
              ? "Choose a lesson to review one idea per scene. Your previous ratings stay saved."
              : "Watch a lesson, then turn its drawings and explanations into cards you can practice here."}
          </p>
          {!jobs.length && (
            <button className="learn-primary" type="button" onClick={openPath}>
              Browse paths
              <ArrowRight size={15} />
            </button>
          )}
        </div>
      </div>
      {!!jobs.length && (
        <div className="learn-lessons">
          {jobs.slice(0, all ? jobs.length : 4).map((job) => (
            <button
              type="button"
              key={job.id}
              disabled={disabled}
              onClick={() => onAdd(job.id)}
            >
              {job.poster ? (
                <img loading="lazy" alt="" src={job.poster} />
              ) : (
                <span className="learn-symbol">
                  <Layers size={19} />
                </span>
              )}
              <span>
                <strong>{job.title || job.topic}</strong>
                <small>
                  {job.scene_count} {job.scene_count === 1 ? "scene" : "scenes"}{" "}
                  · {clock(job.total_seconds ?? job.published_seconds)}
                </small>
              </span>
              <Plus size={17} />
              <span className="sr-only">Make flashcards</span>
            </button>
          ))}
          {jobs.length > 4 && (
            <button
              className="learn-more"
              type="button"
              onClick={() => showAll(!all)}
            >
              {all
                ? "Show fewer lessons"
                : "Show all " + jobs.length + " lessons"}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
