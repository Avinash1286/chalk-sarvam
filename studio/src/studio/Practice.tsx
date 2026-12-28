import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from "react";
import { Play, Square } from "lucide-react";
import { ApiError, request, type VideoJob } from "./api";
import { useMemory } from "./Memory";
import { practiceOutcome } from "./revision";
import {
  advance,
  answerQuestion,
  replayRange,
  startRound,
  type Exercise,
} from "./studyPractice";

const secondary =
  "inline-flex min-h-10 items-center justify-center gap-1.5 rounded-xl border bg-card px-3 text-sm font-medium hover:bg-muted disabled:opacity-50";
const primary =
  "min-h-10 rounded-xl bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90";

type Props = {
  job: VideoJob;
  videoRef: RefObject<HTMLVideoElement | null>;
  onSeek: (seconds: number) => void;
  locked: boolean;
  visible: boolean;
};

export function Practice(props: Props) {
  const [items, setItems] = useState<Exercise[]>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  const { job, visible } = props;
  useEffect(() => {
    let stale = false;
    setError("");
    function removed(event: Event) {
      if ((event as CustomEvent<string>).detail === job.study?.document) {
        stale = true;
        setItems([]);
      }
    }
    window.addEventListener("chalk-document-removed", removed);
    void request<{ items: Exercise[] }>(
      "jobs/" + encodeURIComponent(job.id) + "/practice",
    )
      .then((data) => {
        if (!stale) setItems(data.items);
      })
      .catch((err) => {
        if (stale) return;
        if (err instanceof ApiError && [404, 410].includes(err.status))
          setItems([]);
        else setError("Couldn’t load practice questions.");
      });
    return () => {
      stale = true;
      window.removeEventListener("chalk-document-removed", removed);
    };
  }, [job.id, job.study?.document, attempt]);
  return (
    <section
      hidden={!visible}
      aria-label="Lesson practice"
      className="rounded-2xl border bg-card p-3 text-sm wrap-anywhere sm:p-4"
    >
      {error ? (
        <p role="alert">
          {error}{" "}
          <button
            type="button"
            className="underline"
            onClick={() => retry((i) => i + 1)}
          >
            Retry practice
          </button>
        </p>
      ) : items?.length ? (
        <Quiz items={items} {...props} />
      ) : (
        <p role="status">
          {items
            ? "No questions are available for this lesson."
            : "Opening practice…"}
        </p>
      )}
    </section>
  );
}

function Quiz({
  items,
  job,
  videoRef,
  onSeek,
  locked,
  visible,
}: Props & { items: Exercise[] }) {
  const [round, setRound] = useState(() => startRound(items));
  const memory = useMemory();
  const [playing, setPlaying] = useState(false);
  const [playError, setPlayError] = useState("");
  const session = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const feedback = useRef<HTMLDivElement>(null);
  const { index, picked, revealed, missed } = round;
  const item = round.items[index];
  const total = round.items.length;
  useLayoutEffect(() => {
    if (visible)
      heading.current?.parentElement?.scrollIntoView({ block: "nearest" });
  }, [visible, index, round.items]);

  function stop() {
    session.current?.abort();
    session.current = null;
    setPlaying(false);
  }
  useEffect(() => {
    if (!visible || locked) stop();
    return () => session.current?.abort();
  }, [visible, locked]);

  const clip = item && replayRange(item, job);
  function replay() {
    if (playing) return stop();
    const video = videoRef.current;
    if (!clip || !video || locked) return;
    if (video.readyState < video.HAVE_METADATA) {
      setPlayError("The video is still loading. Try replay again in a moment.");
      return;
    }
    const controller = new AbortController();
    session.current = controller;
    const { signal } = controller;
    setPlayError("");
    setPlaying(true);
    let frame = 0;
    // Stop on the final frame of this explanation. Do not draw the next
    // scene while waiting for another browser animation frame.
    const lastFrame = Math.max(clip.start, clip.end - 1 / 25);
    const tick = () => {
      if (signal.aborted) return;
      if (!video.seeking && video.currentTime >= lastFrame) {
        stop();
        return;
      }
      frame = requestAnimationFrame(tick);
    };
    signal.addEventListener(
      "abort",
      () => {
        cancelAnimationFrame(frame);
        video.pause();
      },
      { once: true },
    );
    onSeek(clip.start);
    void video
      .play()
      .then(() => {
        if (signal.aborted) return;
        video.addEventListener("pause", stop, { signal });
        document.addEventListener("visibilitychange", stop, { signal });
        video.scrollIntoView({ block: "nearest" });
        tick();
      })
      .catch(() => {
        if (signal.aborted) return;
        stop();
        setPlayError("Use the video controls to play this scene.");
      });
  }
  function answer(pick?: number | boolean) {
    const next =
      pick === undefined
        ? { ...round, revealed: true }
        : answerQuestion(round, pick);
    if (next === round) return;
    if (pick !== undefined)
      void memory.save(job.id, practiceOutcome(item, pick));
    setRound(next);
    // The action that triggered this is now disabled or has left the DOM.
    requestAnimationFrame(() => {
      feedback.current?.focus({ preventScroll: true });
      feedback.current?.scrollIntoView({ block: "nearest" });
    });
  }
  function move(next: typeof round) {
    stop();
    setPlayError("");
    setRound(next);
    requestAnimationFrame(() =>
      heading.current?.focus({ preventScroll: true }),
    );
  }

  if (!item)
    return (
      <div className="scroll-my-5 space-y-3">
        <h3 ref={heading} tabIndex={-1} className="font-semibold">
          Practice complete
        </h3>
        <p role="status">
          {total - missed.length} of {total} correct
          {missed.length ? " · " + missed.length + " to revisit" : ""}
        </p>
        {missed.length > 0 && (
          <div>
            <h4 className="font-medium">Missed concepts</h4>
            <ul className="max-h-44 list-inside list-disc space-y-2 overflow-auto py-2 text-muted-foreground">
              {missed.map((q) => (
                <li key={q.id}>
                  Page {q.page} · <bdi>{q.question}</bdi>
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          {missed.length > 0 && (
            <button
              className={primary}
              type="button"
              onClick={() => move(startRound(missed))}
            >
              Retry missed concepts
            </button>
          )}
          <button
            className={secondary}
            type="button"
            onClick={() => move(startRound(items))}
          >
            Try again
          </button>
        </div>
      </div>
    );

  const flash = item.answer === null;
  const answered = picked !== undefined;
  const correct = flash ? picked === true : picked === item.answer;
  return (
    <div className="scroll-my-5 space-y-3">
      <p className="text-xs text-muted-foreground">
        Question {index + 1} of {total} · Page {item.page}
      </p>
      <h3 ref={heading} tabIndex={-1} className="font-semibold">
        {flash && "Explain this idea in your own words. "}
        <bdi>{item.question}</bdi>
      </h3>
      {flash ? (
        !revealed && (
          <button type="button" className={secondary} onClick={() => answer()}>
            Show answer
          </button>
        )
      ) : (
        <div
          role="group"
          aria-label="Answer choices"
          className="grid grid-cols-1 gap-2"
        >
          {item.choices.map((choice, i) => (
            <button
              key={i}
              type="button"
              aria-pressed={picked === i}
              disabled={answered}
              onClick={() => answer(i)}
              className={
                "flex min-h-11 items-baseline gap-2 rounded-xl border p-2.5 text-left " +
                (!answered
                  ? "hover:bg-accent"
                  : i === item.answer
                    ? "border-emerald-500 bg-emerald-50"
                    : picked === i
                      ? "border-amber-400 bg-amber-50"
                      : "")
              }
            >
              <strong>{String.fromCharCode(65 + i)}</strong>
              <bdi className="min-w-0">{choice}</bdi>
            </button>
          ))}
        </div>
      )}
      {revealed && (
        <div
          ref={feedback}
          tabIndex={-1}
          className="scroll-my-5 space-y-3 rounded-xl"
        >
          <div
            role="status"
            className="space-y-1 rounded-xl bg-muted p-3 leading-relaxed"
          >
            <strong>
              {flash
                ? answered
                  ? correct
                    ? "Remembered"
                    : "Marked for review"
                  : "Compare your explanation"
                : correct
                  ? "Correct"
                  : "Not quite. Correct answer · " +
                    String.fromCharCode(65 + item.answer!)}
            </strong>
            {!flash && !correct && (
              <p dir="auto" className="font-medium">
                {item.choices[item.answer!]}
              </p>
            )}
            <p dir="auto">{item.explanation}</p>
          </div>
          {playError && <p role="alert">{playError}</p>}
          <div className="flex flex-wrap gap-2">
            <button
              className={secondary}
              type="button"
              disabled={locked || !clip}
              onClick={replay}
            >
              {playing ? (
                <>
                  <Square size={14} aria-hidden />
                  Stop replay
                </>
              ) : (
                <>
                  <Play size={14} aria-hidden />
                  Replay explanation
                </>
              )}
            </button>
            {answered ? (
              <button
                className={primary}
                type="button"
                onClick={() => move(advance(round))}
              >
                {index + 1 === total ? "See results" : "Next question"}
              </button>
            ) : (
              [true, false].map((result) => (
                <button
                  key={String(result)}
                  type="button"
                  className={secondary}
                  onClick={() => answer(result)}
                >
                  {result ? "I knew it" : "Review again"}
                </button>
              ))
            )}
          </div>
        </div>
      )}
    </div>
  );
}
