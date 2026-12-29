import { Coach, type CoachLanguage } from "./Coach";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  BookOpen,
  ChevronRight,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { ApiError, request, type VideoJob } from "./api";
import { clock, type Region } from "./live/moment";
import { useMemory } from "./Memory";
import { loadProgress, resolveCard } from "./progressData";
import {
  activityNames,
  pathProgress,
  prioritize,
  weak,
  type Card,
  type Grade,
} from "./revision";

const small = "text-sm leading-relaxed text-muted-foreground";
const panel = "rounded-2xl border bg-card p-4 sm:p-5";
const button =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-xl border bg-card px-3 text-sm font-medium hover:bg-muted disabled:opacity-50";
const primary =
  button + " !bg-primary !text-primary-foreground hover:opacity-90";
type Snapshot = Awaited<ReturnType<typeof loadProgress>>;
type Props = {
  draftLesson?: (topic: string, language: string) => void;
  voiceLanguage?: CoachLanguage;
  jobs: VideoJob[];
  openPath: (id: string | null) => void;
  tutorEnabled?: boolean;
  openLesson: (job: string, atMs: number, mode?: "ask" | "teach") => void;
};
const stamp = (time: number) =>
  new Date(time).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });

export function Progress({
  draftLesson,
  voiceLanguage,
  jobs,
  openPath,
  openLesson,
  tutorEnabled,
}: Props) {
  const { settled } = useMemory();
  const [data, setData] = useState<Snapshot>();
  const [selection, select] = useState<string>();
  const [filter, filterBy] = useState("Due now");
  const [message, notify] = useState("");
  const [error, setError] = useState("");
  const [tick, update] = useState(Date.now);
  const [reload, refresh] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setError("");
    void settled()
      .then(async () => {
        if (signal.aborted) return;
        const snapshot = await loadProgress(signal);
        if (!signal.aborted) {
          update(Date.now());
          setData(snapshot);
        }
      })
      .catch(() => {
        if (!signal.aborted) setError("Couldn’t load your progress.");
      });
    const timer = window.setInterval(() => update(Date.now()), 15_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [reload, settled]);

  async function change(card: Card, grade?: Grade) {
    if (busy) return;
    setBusy(true);
    setError("");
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
      notify(
        next
          ? "Next review " + stamp(next.due) + "."
          : "Card removed from My learning.",
      );
      update(Date.now());
      select(undefined);
      filterBy("Due now");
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
    <div role="alert" className="rounded-xl border p-4 text-sm">
      {error}{" "}
      <button
        className="underline"
        type="button"
        onClick={() => refresh((n) => n + 1)}
      >
        Refresh
      </button>
    </div>
  );
  if (!data)
    return (
      <div className="mx-auto max-w-3xl p-5">
        {retry || <p role="status">Loading your progress…</p>}
      </div>
    );
  const now = tick + data.offset;
  const paths = data.paths;
  const chapters = paths.flatMap((p) => p.chapters);
  const library = new Map(jobs.map((j) => [j.id, j]));
  const cards = prioritize(
    data.cards.filter((c) => library.has(c.job)),
    now,
  );
  const title = (card: Card) =>
    library.get(card.job)?.title ||
    library.get(card.job)?.topic ||
    "Saved lesson";
  const filters: Record<string, Card[]> = {
    "Due now": cards.filter((c) => c.due <= now),
    "Needs practice": cards.filter(weak),
    "Saved doubts": cards.filter((c) => c.kind === "doubt"),
    "All cards": cards,
  };
  const queue = filters[filter];
  const current = queue.find((c) => c.id === selection) ?? queue[0];
  const history = cards
    .flatMap((card) => card.recent.map((event) => ({ ...event, card })))
    .sort((a, b) => b.time - a.time)
    .slice(0, 8);
  const chapterCount = chapters.filter((c) => c.completed).length;
  const stats = [
    ["Due now", filters["Due now"].length],
    ["To strengthen", filters["Needs practice"].length],
    ["Review cards", cards.length],
    ["Chapters done", chapterCount + " / " + chapters.length],
  ];
  const revisit = (card: Card) => {
    const job = library.get(card.job);
    const cut = job?.sceneEnds[card.scene - 2] ?? 0;
    openLesson(
      card.job,
      card.kind === "scene" ? Math.ceil(cut * 25 - 1e-8) * 40 : card.atMs,
    );
  };
  return (
    <div className="mx-auto max-w-4xl space-y-6 px-4 py-6 wrap-anywhere sm:px-7 sm:py-9">
      <header>
        <h1 className="text-3xl font-semibold tracking-tight">My learning</h1>
        <p className={"mt-1 " + small}>
          Return to the ideas that need another look.
        </p>
      </header>
      <Coach
        draftLesson={draftLesson}
        voiceLanguage={voiceLanguage}
        tutorEnabled={tutorEnabled}
        openLesson={openLesson}
        openPath={openPath}
      />
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4 sm:gap-3">
        {stats.map(([label, value]) => (
          <div
            key={label}
            className="flex flex-col-reverse gap-1 rounded-2xl bg-muted p-4"
          >
            <dt className={small}>{label}</dt>
            <dd className="text-2xl font-semibold tracking-tight tabular-nums">
              {value}
            </dd>
          </div>
        ))}
      </dl>
      {retry}
      <section aria-label="Revision">
        <div
          role="group"
          aria-label="Choose review cards"
          className="flex flex-wrap gap-2"
        >
          {Object.entries(filters).map(([label, items]) => (
            <button
              key={label}
              type="button"
              disabled={busy}
              aria-pressed={filter === label}
              onClick={() => {
                filterBy(label);
                select(undefined);
                notify("");
              }}
              className="inline-flex min-h-10 items-center gap-2 rounded-full border px-3 text-sm hover:bg-muted aria-pressed:bg-primary aria-pressed:text-primary-foreground"
            >
              {label} <span className="text-xs opacity-80">{items.length}</span>
            </button>
          ))}
        </div>
        <p role="status" className="mt-2 text-sm text-emerald-800">
          {message}
        </p>
        {current ? (
          <div className="mt-3 grid gap-3 md:grid-cols-[minmax(0,1fr)_15rem]">
            <Flashcard
              key={current.id + ":" + current.attempts}
              card={current}
              title={title(current)}
              source={library.get(current.job)?.download_url}
              now={now}
              busy={busy || !!error}
              revisit={
                library.get(current.job)?.preview_url
                  ? () => revisit(current)
                  : undefined
              }
              change={(result) => void change(current, result)}
            />
            <div
              className="max-h-72 space-y-1 overflow-auto pr-1 md:max-h-96"
              aria-label="Review queue"
              role="group"
            >
              {queue.map((card) => (
                <button
                  type="button"
                  key={card.id}
                  disabled={busy}
                  aria-pressed={card.id === current.id}
                  onClick={() => {
                    select(card.id);
                    notify("");
                  }}
                  className="w-full rounded-xl border border-transparent p-3 text-left hover:bg-muted aria-pressed:border-border aria-pressed:bg-muted"
                >
                  <p className="truncate text-sm font-medium">{title(card)}</p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {activityNames[card.kind]} · {clock(card.atMs / 1000)}
                  </p>
                  <p
                    className={
                      "mt-1 text-xs " +
                      (weak(card) ? "text-amber-800" : "text-muted-foreground")
                    }
                  >
                    {card.due <= now
                      ? weak(card)
                        ? "Review first"
                        : "Due now"
                      : stamp(card.due)}
                  </p>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className={panel + " mt-3"}>
            <h2 className="font-semibold">
              {!cards.length
                ? "Start a review deck"
                : filter === "Due now"
                  ? "You’re caught up"
                  : "No cards in this group"}
            </h2>
            <p className={small}>
              {!cards.length
                ? "Choose Make flashcards under a finished lesson. Practice and teach-back attempts also add cards automatically."
                : filter === "Due now"
                  ? "Next review " + stamp(cards[0].due) + "."
                  : filter === "Saved doubts"
                    ? "Pause a lesson and choose Save this doubt to return to the exact moment."
                    : "Missed concepts will appear here until a successful scheduled review."}
            </p>
            {!cards.length && (
              <button
                type="button"
                className={button + " mt-3"}
                onClick={() => openPath(null)}
              >
                Browse paths <ArrowRight size={15} aria-hidden />
              </button>
            )}
          </div>
        )}
      </section>
      {paths.length > 0 && (
        <section className={panel}>
          <h2 className="mb-1 text-lg font-semibold">Learning paths</h2>
          {paths.map((path) => {
            const done = path.chapters.filter((c) => c.completed).length;
            const { next, revisit, count, initial, practiced } = pathProgress(
              path.chapters,
            );
            return (
              <button
                type="button"
                key={path.id}
                onClick={() => openPath(path.id)}
                className="flex w-full items-center gap-3 rounded-lg py-3 text-left hover:bg-muted"
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">
                    {path.title || path.goal}
                  </span>
                  <span className={"block truncate " + small}>
                    {revisit
                      ? "Revisit · " + revisit
                      : next
                        ? "Next up · " + next
                        : "Path complete"}
                  </span>
                  {count > 0 && (
                    <span className="block text-xs text-muted-foreground">
                      Same {count === 1 ? "chapter" : count + " chapters"} ·{" "}
                      {initial} correct on first check, {practiced} in practice
                    </span>
                  )}
                  <progress
                    aria-label="Chapters complete"
                    value={done}
                    max={path.chapters.length}
                    className="h-1.5 w-full accent-emerald-700"
                  />
                </span>
                <span className="text-sm tabular-nums">
                  {done} / {path.chapters.length}
                </span>
                <ChevronRight size={16} aria-hidden />
              </button>
            );
          })}
        </section>
      )}
      {history.length > 0 && (
        <section className={panel}>
          <h2 className="text-lg font-semibold">Recent attempts</h2>
          <ol className="mt-2 divide-y">
            {history.map(({ card, time, grade, review }, i) => (
              <li
                key={i}
                className="flex flex-wrap items-center gap-2 py-3 text-sm"
              >
                <span className="min-w-40 flex-1">
                  <span className="block truncate font-medium">
                    {title(card)}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {stamp(time)} · {activityNames[card.kind]}
                    {review && " · Flashcard"}
                  </span>
                </span>
                <span
                  className={
                    grade === "known" ? "text-emerald-800" : "text-amber-800"
                  }
                >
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
      <p className={small}>
        Chalk keeps your progress and lesson timestamps. Your spoken answers and
        tutor conversations stay out of the deck. Remove a card to clear its
        review history.
      </p>
    </div>
  );
}

// A held frame from the owner’s MP4, with text locations covered until recall.
function EvidenceFrame({
  source,
  atMs,
  marks,
  revealed,
}: {
  source: string;
  atMs: number;
  marks?: Region[];
  revealed?: boolean;
}) {
  const [ready, show] = useState(false);
  const [failed, fail] = useState(false);
  return (
    <div className="relative mt-3 overflow-hidden rounded-lg border">
      <video
        src={source}
        aria-label={"Original lesson frame at " + clock(atMs / 1000)}
        muted
        playsInline
        disablePictureInPicture
        preload="metadata"
        className={ready ? "block aspect-video w-full" : "hidden"}
        onLoadedMetadata={({ currentTarget: v }) => {
          v.currentTime = Math.max(
            0,
            Math.min(atMs / 1000, v.duration - 0.001),
          );
        }}
        onSeeked={() => show(true)}
        onError={() => {
          show(false);
          fail(true);
        }}
      />
      {!ready && (
        <p className={small}>
          {failed
            ? "Frame unavailable. Revisit the lesson to review this drawing."
            : "Finding the drawing…"}
        </p>
      )}
      {ready &&
        marks?.map(({ id, kind, box: [l, t, r, b] }, i) => (
          <span
            key={id}
            aria-hidden="true"
            className={
              "absolute grid place-items-center border-2 border-blue-700 " +
              (!revealed && kind === "text" ? "bg-blue-50" : "")
            }
            style={{
              left: l * 100 + "%",
              top: t * 100 + "%",
              width: (r - l) * 100 + "%",
              height: (b - t) * 100 + "%",
            }}
          >
            <b
              className={
                "rounded bg-blue-800 px-1 text-xs text-white " +
                (kind === "text" && !revealed
                  ? ""
                  : "absolute left-0 " +
                    (t > 0.12 ? "bottom-full" : "top-full"))
              }
            >
              {"ABCD"[i]}
            </b>
          </span>
        ))}
    </div>
  );
}

function Flashcard({
  card,
  title,
  source,
  now,
  busy,
  revisit,
  change,
}: {
  card: Card;
  title: string;
  source?: string | null;
  now: number;
  busy: boolean;
  revisit?: () => void;
  change: (result?: Grade) => void;
}) {
  const [copy, setCopy] = useState<{
    prompt: string;
    answer: string;
    marks?: Region[];
  }>();
  const [failed, fail] = useState(false);
  const [retry, reload] = useState(0);
  const [revealed, reveal] = useState(false);
  const [confirm, ask] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    fail(false);
    resolveCard(card, signal, Boolean(source))
      .then((value) => {
        if (!signal.aborted) setCopy(value);
      })
      .catch(() => {
        if (!signal.aborted) fail(true);
      });
    return () => controller.abort();
  }, [card, retry, source]);
  return (
    <article
      className={panel + " flex min-h-72 flex-col gap-4"}
      aria-label="Flashcard"
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium text-muted-foreground">
            {activityNames[card.kind]} · Scene {card.scene} ·{" "}
            {clock(card.atMs / 1000)}
          </p>
          <h2 className="mt-1 text-sm font-medium">{title}</h2>
        </div>
        <button
          type="button"
          aria-label="Remove card"
          className="rounded-lg p-2 hover:bg-muted"
          disabled={busy}
          onClick={() => ask(true)}
        >
          <Trash2 size={16} aria-hidden />
        </button>
      </div>
      {confirm && (
        <div
          role="group"
          aria-label="Remove review card"
          className="space-x-2 rounded-xl border p-3 text-sm"
        >
          <p className="mb-2">Remove this card and its practice history?</p>
          <button
            className={button}
            type="button"
            disabled={busy}
            onClick={() => ask(false)}
          >
            Cancel
          </button>
          <button
            className={button + " text-destructive"}
            type="button"
            disabled={busy}
            onClick={() => change()}
          >
            Remove
          </button>
        </div>
      )}
      {copy ? (
        <>
          <p
            dir="auto"
            className="whitespace-pre-line text-xl leading-relaxed font-semibold"
          >
            {copy.prompt}
          </p>
          {source && copy.marks && (
            <EvidenceFrame
              source={source}
              atMs={card.atMs}
              marks={copy.marks}
              revealed={revealed}
            />
          )}
          {revealed && (
            <div
              className="rounded-xl bg-muted p-4 text-sm leading-relaxed"
              role="status"
            >
              <p dir="auto" className="whitespace-pre-line">
                {copy.answer}
              </p>
              {source &&
                !copy.marks &&
                !["practice", "teachback"].includes(card.kind) && (
                  <EvidenceFrame source={source} atMs={card.atMs} />
                )}
              {card.due > now && (
                <p className="mt-2 text-xs text-muted-foreground">
                  Early practice keeps your next review on {stamp(card.due)}{" "}
                  unless you need another try.
                </p>
              )}
            </div>
          )}
        </>
      ) : failed ? (
        <p className={small} role="alert">
          Couldn’t load the original.{" "}
          <button
            type="button"
            className="underline"
            onClick={() => reload((x) => x + 1)}
          >
            Retry
          </button>
        </p>
      ) : (
        <p role="status" className={small}>
          Opening the source…
        </p>
      )}
      <div className="mt-auto flex flex-wrap items-center gap-2">
        {copy &&
          (revealed ? (
            <>
              <button
                type="button"
                disabled={busy}
                className={button}
                onClick={() => change("again")}
              >
                <RotateCcw size={14} aria-hidden /> Again in 10 min
              </button>
              <button
                type="button"
                disabled={busy}
                className={primary}
                onClick={() => change("known")}
              >
                I remembered
              </button>
            </>
          ) : (
            <button
              type="button"
              disabled={busy}
              className={primary}
              onClick={() => reveal(true)}
            >
              Reveal answer
            </button>
          ))}
        {revisit && (
          <button
            type="button"
            disabled={busy}
            className={button}
            onClick={revisit}
          >
            <BookOpen size={15} aria-hidden /> Revisit lesson
          </button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        {card.attempts
          ? card.known + " of " + card.attempts + " recalled or correct"
          : "New card"}{" "}
        · {card.due <= now ? "Due now" : "Next " + stamp(card.due)}
      </p>
    </article>
  );
}
