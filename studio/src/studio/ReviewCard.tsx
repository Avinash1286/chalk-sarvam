import { useEffect, useId, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Maximize2,
  Minimize2,
  Play,
  RotateCcw,
  RotateCw,
  Trash2,
} from "lucide-react";
import { clock, type Region } from "./live/moment";
import { resolveCard } from "./progressData";
import { activityNames, type Card, type Grade } from "./revision";

export const stamp = (time: number) =>
  new Date(time).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });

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
    <div className="learn-frame">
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
        onLoadedData={({ currentTarget: v }) => {
          if (!v.seeking && atMs === 0) show(true);
        }}
        onSeeked={() => show(true)}
        onError={() => {
          show(false);
          fail(true);
        }}
      />
      {!ready && (
        <p className="learn-frame-note">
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

type Content = { prompt: string; answer: string; marks?: Region[] };

function Prompt({ text }: { text: string }) {
  const [lead, ...lines] = text.split("\n");
  const gap = lead === "Which label fills the gap?";
  if (gap) {
    return (
      <>
        <p className="learn-instruction">{lead}</p>
        <p className="learn-question" dir="auto">
          {lines
            .join("\n")
            .split("_____")
            .map((s, i) => (
              <span key={i}>
                {i > 0 && (
                  <span className="learn-blank">
                    <span className="sr-only"> blank </span>
                  </span>
                )}
                {s}
              </span>
            ))}
        </p>
      </>
    );
  }
  return (
    <>
      <p className="learn-question" dir="auto">
        {lead}
      </p>
      {!!lines.length && (
        <p className="learn-detail" dir="auto">
          {lines.join("\n")}
        </p>
      )}
    </>
  );
}

type Props = {
  card: Card;
  title: string;
  source?: string | null;
  busy: boolean;
  focus: boolean;
  now: number;
  revisit?: () => void;
  change: (grade?: Grade) => void;
  toggleFocus: () => void;
  prev?: () => void;
  next?: () => void;
};

export function ReviewCard({
  card,
  title,
  source,
  busy,
  focus,
  now,
  revisit,
  change,
  toggleFocus,
  prev,
  next,
}: Props) {
  const [copy, setCopy] = useState<Content>();
  const [failed, fail] = useState(false);
  const [retry, reload] = useState(0);
  const [back, turn] = useState(false);
  const [viewed, remember] = useState(false);
  const remove = useRef<HTMLDialogElement>(null);
  const face = useRef<HTMLButtonElement>(null);
  const faceId = useId();
  useEffect(() => {
    const controller = new AbortController(),
      { signal } = controller;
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
  function flip() {
    if (!copy || busy) return;
    remember(true);
    turn(!back);
    face.current?.focus({ preventScroll: true });
  }
  const time = clock(card.atMs / 1000);
  const answerFrame =
    source && !copy?.marks && !["practice", "teachback"].includes(card.kind);
  const answerLines = copy?.answer.split("\n") ?? [];
  const emphasis =
    answerLines.length > 1 &&
    answerLines[0].length <= 52 &&
    ["scene", "practice"].includes(card.kind);
  const side = back ? "answer" : "question";
  return (
    <article
      className="learn-study"
      aria-label="Flashcard"
      onKeyDown={(e) => {
        if (
          busy ||
          e.altKey ||
          e.ctrlKey ||
          e.metaKey ||
          e.shiftKey ||
          remove.current?.open
        )
          return;
        if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
          e.preventDefault();
          (e.key === "ArrowRight" ? next : prev)?.();
        }
      }}
    >
      <div className="learn-card-head">
        <button
          type="button"
          disabled={busy || !revisit}
          className="learn-origin"
          aria-label="Revisit lesson"
          title={title + " · " + time}
          onClick={revisit}
        >
          <span className="learn-play">
            <Play size={14} fill="currentColor" />
          </span>
          <span>
            <strong dir="auto">{title}</strong>
            <small>
              {activityNames[card.kind]} · Scene {card.scene} · {time}
            </small>
          </span>
        </button>
        <button
          className="learn-icon"
          type="button"
          disabled={busy}
          onClick={toggleFocus}
          title={focus ? "Exit focus mode" : "Focus mode"}
          aria-label={focus ? "Exit focus mode" : "Focus mode"}
        >
          {focus ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
        </button>
        <button
          className="learn-icon learn-remove"
          type="button"
          disabled={busy}
          aria-label="Remove card"
          title="Remove card"
          onClick={() => remove.current?.showModal()}
        >
          <Trash2 size={17} />
        </button>
      </div>
      <dialog
        className="learn-confirm"
        ref={remove}
        aria-labelledby={faceId + "-remove"}
      >
        <h3 id={faceId + "-remove"}>Remove this flashcard?</h3>
        <p>
          This also clears its practice history. The lesson stays in your
          gallery.
        </p>
        <form method="dialog">
          <button className="learn-more">Cancel</button>
          <button
            className="learn-danger"
            onClick={() => {
              remove.current?.close();
              change();
            }}
            type="button"
          >
            Remove
          </button>
        </form>
      </dialog>
      <div className="learn-stack" data-side={side}>
        {copy ? (
          <div className="learn-paper">
            <div className="learn-turn">
              <div className="learn-face learn-front" aria-hidden={back}>
                <div className="learn-type">Question</div>
                <div
                  className="learn-content"
                  id={faceId + "-question"}
                  data-long={copy.prompt.length > 150}
                >
                  <Prompt text={copy.prompt} />
                </div>
                <div className="learn-hint">
                  <RotateCw size={15} /> Tap to flip
                </div>
              </div>
              <div className="learn-face learn-back" aria-hidden={!back}>
                <div className="learn-type">
                  <Check size={13} /> Answer
                </div>
                <div
                  className="learn-content"
                  id={faceId + "-answer"}
                  data-long={copy.answer.length > 150}
                  dir="auto"
                >
                  {emphasis && <p className="learn-key">{answerLines[0]}</p>}
                  <p className="learn-solution">
                    {answerLines.slice(emphasis ? 1 : 0).join("\n")}
                  </p>
                  {answerFrame && (
                    <div className="learn-still">
                      {viewed && (
                        <EvidenceFrame source={source} atMs={card.atMs} />
                      )}
                    </div>
                  )}
                </div>
                <div className="learn-hint">
                  <RotateCcw size={15} /> Show question
                </div>
              </div>
            </div>
            <button
              ref={face}
              type="button"
              className="learn-flip-surface"
              disabled={busy}
              aria-label={back ? "Show question" : "Flip card"}
              aria-describedby={faceId + "-" + side}
              onClick={flip}
            />
            <span className="sr-only" aria-live="polite">
              {back ? copy.answer : ""}
            </span>
          </div>
        ) : (
          <div className="learn-loading">
            {failed ? (
              <div role="alert">
                Couldn’t open the original lesson.{" "}
                <button
                  type="button"
                  className="underline"
                  onClick={() => reload((n) => n + 1)}
                >
                  Retry
                </button>
              </div>
            ) : (
              <span role="status">Opening the card…</span>
            )}
          </div>
        )}
      </div>
      {source && copy?.marks && (
        <div className="learn-targets">
          <EvidenceFrame
            source={source}
            atMs={card.atMs}
            marks={copy.marks}
            revealed={back}
          />
        </div>
      )}
      <div className="learn-controls">
        <button
          className="learn-arrow"
          type="button"
          disabled={busy || !prev}
          aria-label="Previous card"
          title="Previous card (←)"
          onClick={prev}
        >
          <ArrowLeft size={19} />
        </button>
        {copy && back ? (
          <div className="learn-grades">
            <button
              type="button"
              className="learn-again"
              disabled={busy}
              onClick={() => change("again")}
            >
              <RotateCcw size={16} />
              Again in 10 min
            </button>
            <button
              type="button"
              className="learn-known"
              disabled={busy}
              onClick={() => change("known")}
            >
              <Check size={17} />I remembered
            </button>
          </div>
        ) : (
          <button
            className="learn-primary learn-reveal"
            type="button"
            aria-label="Reveal answer"
            onClick={flip}
            disabled={busy || !copy}
          >
            Reveal answer <kbd aria-hidden>Space</kbd>
          </button>
        )}
        <button
          className="learn-arrow"
          type="button"
          disabled={busy || !next}
          aria-label="Next card"
          title="Next card (→)"
          onClick={next}
        >
          <ArrowRight size={19} />
        </button>
      </div>
      <div className="learn-card-meta">
        <span>
          {card.attempts
            ? card.known + " of " + card.attempts + " recalled or correct"
            : "New card"}
        </span>
        <span>
          {card.due > now ? "Scheduled " + stamp(card.due) : "Due now"}
        </span>
        {revisit && (
          <button type="button" disabled={busy} onClick={revisit}>
            Watch at {card.kind === "scene" ? "scene start" : time}
          </button>
        )}
      </div>
      {card.due > now && back && (
        <p className="learn-early">
          Remembering this card early keeps its scheduled review date.
        </p>
      )}
    </article>
  );
}
