import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Check, Crosshair, RotateCcw, Undo2, X } from "lucide-react";
import type { Cue, Region } from "./moment";
import { describePart } from "./pointTargets";
import {
  checkVisual,
  deal,
  visualAttempt,
  visualExercises,
  visualPrompt,
  type VisualAttempt,
  type VisualExercise,
} from "./visual";
import "./visual.css";

const titles = {
  identify: "Find the drawing",
  sequence: "Order the steps",
  match: "Match the labels",
  predict: "Predict the next step",
};
const letter = (task: VisualExercise, part: Region) =>
  "ABCD"[task.targets.indexOf(part)];
const badgeStyle = ({ box: [left, top] }: Region) => ({
  ...(left > 0.83 && { left: "auto", right: 0 }),
  ...(top < 0.12 && { transform: "none" }),
});
const position = ({ box: [l, t, r, b] }: Region) => ({
  left: l * 100 + "%",
  top: t * 100 + "%",
  width: (r - l) * 100 + "%",
  height: (b - t) * 100 + "%",
});

type Turn = {
  task: VisualExercise;
  picks: string[];
  choose: (id: string) => void;
  checks?: boolean[];
};

function Board({
  video,
  task,
  picks,
  choose,
  checks,
  missing,
  setMissing,
}: Turn & {
  video: HTMLVideoElement;
  missing: boolean;
  setMissing: (value: boolean) => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    // This is a local display surface only. Never seek, export or upload it.
    const surface = canvas.current!;
    function paint() {
      if (
        !video.videoWidth ||
        video.seeking ||
        video.readyState < video.HAVE_CURRENT_DATA
      ) {
        setMissing(true);
        return;
      }
      surface.width = video.videoWidth;
      surface.height = video.videoHeight;
      const ctx = surface.getContext("2d");
      if (!ctx) return setMissing(true);
      ctx.drawImage(video, 0, 0);
      setMissing(false);
    }
    paint();
    video.addEventListener("seeked", paint);
    video.addEventListener("loadeddata", paint);
    return () => {
      video.removeEventListener("seeked", paint);
      video.removeEventListener("loadeddata", paint);
    };
  }, [video, setMissing]);

  const predict = task.kind === "predict";
  return (
    <div className="visual-frame">
      <canvas ref={canvas} role="img" aria-label="Paused lesson diagram" />
      {missing && (
        <p role="alert">
          Frame unavailable. Return to the lesson and pause again.
        </p>
      )}
      {!missing &&
        task.targets.map((r) => {
          const n = picks.indexOf(r.id);
          const right = task.expected.indexOf(r);
          const badge = letter(task, r);
          if (checks) {
            if (right < 0 && n < 0) return null;
            return (
              <span
                key={r.id}
                style={position(r)}
                className={
                  "visual-zone " + (right < 0 ? "was-wrong" : "is-answer")
                }
                aria-hidden="true"
              >
                <b style={badgeStyle(r)}>
                  {badge}
                  {task.kind === "sequence" && " · " + (right + 1)}
                </b>
              </span>
            );
          }
          if (predict)
            return (
              <span
                key={r.id}
                style={position(r)}
                className="visual-zone is-covered"
                aria-hidden="true"
              >
                ?
              </span>
            );
          return (
            <button
              key={r.id}
              type="button"
              className={
                "visual-zone" + (task.kind === "match" ? " is-covered" : "")
              }
              style={position(r)}
              aria-pressed={n >= 0}
              aria-label={"Mark " + badge + " · " + describePart(r)}
              onClick={() => choose(r.id)}
            >
              <b style={badgeStyle(r)}>
                {badge}
                {n >= 0 && task.expected.length > 1 && " · " + (n + 1)}
              </b>
            </button>
          );
        })}
    </div>
  );
}

type Launch = {
  video: HTMLVideoElement;
  cue: Cue;
  onVisualAttempt?: (result: VisualAttempt) => void;
};

function Question({
  video,
  cue,
  task,
  onVisualAttempt,
  advance,
  last,
}: Launch & {
  task: VisualExercise;
  advance: (correct: boolean) => void;
  last: boolean;
}) {
  const [picks, setPicks] = useState<string[]>([]);
  const [checks, setChecks] = useState<boolean[]>();
  const [missing, setMissing] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  const feedback = useRef<HTMLDivElement>(null);
  const complete = task.expected.length === picks.length;
  const correct = checks?.every(Boolean);
  const match = task.kind === "match";
  const single = task.expected.length === 1;
  const quote = task.kind === "identify" ? task.expected[0].label : task.lead;
  useEffect(() => {
    title.current?.focus();
  }, []);
  useEffect(() => {
    if (checks) feedback.current?.focus();
  }, [checks]);

  function choose(id: string) {
    if (checks) return;
    if (single) return setPicks([id]);
    const slot = picks.indexOf(id);
    if (slot >= 0) setPicks(picks.slice(0, slot));
    else if (!complete) setPicks([...picks, id]);
  }
  function grade() {
    if (checks) return;
    const results = checkVisual(task, picks);
    if (!results) return;
    setChecks(results);
    onVisualAttempt?.(visualAttempt(cue, task, results, describePart));
  }

  return (
    <>
      <h2 ref={title} tabIndex={-1}>
        {visualPrompt(task)}
      </h2>
      {quote && (
        <blockquote lang={cue.language} dir="auto">
          {quote}
        </blockquote>
      )}
      <Board
        video={video}
        task={task}
        picks={picks}
        choose={choose}
        checks={checks}
        missing={missing}
        setMissing={setMissing}
      />
      {!missing &&
        (checks ? (
          <>
            <div ref={feedback} tabIndex={-1} className="visual-result">
              <strong>{correct ? "Correct" : "Here’s the answer"}</strong>
              <ol>
                {task.expected.map((r, i) => (
                  <li key={r.id}>
                    {checks[i] ? (
                      <Check size={16} aria-label="Correct" />
                    ) : (
                      <X size={16} aria-label="Incorrect" />
                    )}
                    <b>
                      {task.kind === "sequence" && i + 1 + ". "}
                      {letter(task, r)}
                    </b>
                    <span lang={cue.language} dir="auto">
                      {r.label}
                    </span>
                    {!checks[i] && (
                      <small>
                        You chose{" "}
                        {
                          "ABCD"[
                            task.targets.findIndex((t) => t.id === picks[i])
                          ]
                        }
                      </small>
                    )}
                  </li>
                ))}
              </ol>
            </div>
            <button
              className="moment-primary"
              type="button"
              onClick={() => advance(!!correct)}
            >
              {last ? "See results" : "Next exercise"}
            </button>
          </>
        ) : (
          <>
            {!single && (
              <div aria-live="polite" className="visual-status">
                {match && !complete ? (
                  <>
                    Place label {picks.length + 1} of {task.targets.length}{" "}
                    <b lang={cue.language} dir="auto">
                      {task.expected[picks.length].label}
                    </b>
                  </>
                ) : complete ? (
                  "All parts selected. Check your answer."
                ) : (
                  "Select part " +
                  (picks.length + 1) +
                  " of " +
                  task.targets.length
                )}
              </div>
            )}
            <div
              className="visual-keys"
              role="group"
              aria-label="Answer choices"
            >
              {task.targets.map((r) => {
                const slot = picks.indexOf(r.id);
                return (
                  <button
                    key={r.id}
                    type="button"
                    aria-pressed={slot >= 0}
                    onClick={() => choose(r.id)}
                  >
                    <b>{letter(task, r)}</b>
                    {task.kind === "predict" ? (
                      <span dir="auto" lang={cue.language}>
                        {r.label}
                      </span>
                    ) : slot >= 0 && !single ? (
                      <span dir="auto" lang={match ? cue.language : "en"}>
                        {match
                          ? task.expected[slot].label
                          : "Step " + (slot + 1)}
                      </span>
                    ) : (
                      <span>{describePart(r)}</span>
                    )}
                  </button>
                );
              })}
            </div>
            <div className="moment-row">
              {!single && (
                <button
                  type="button"
                  disabled={!picks.length}
                  onClick={() => setPicks(picks.slice(0, -1))}
                >
                  <Undo2 size={16} /> Undo
                </button>
              )}
              <button
                className="moment-primary"
                type="button"
                disabled={!complete}
                onClick={grade}
              >
                Check answer
              </button>
            </div>
          </>
        ))}
    </>
  );
}

function Round({
  tasks,
  close,
  ...launch
}: Launch & { tasks: VisualExercise[]; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [deck, setDeck] = useState(tasks);
  const [index, setIndex] = useState(0);
  const [missed, setMissed] = useState<VisualExercise[]>([]);
  const task = deck[index];
  const result = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);
  useEffect(() => {
    dialog.current?.scrollTo(0, 0);
    if (!task) result.current?.focus();
  }, [task]);
  return (
    <dialog
      ref={dialog}
      className="visual-practice"
      aria-label="Visual practice"
      onCancel={close}
    >
      <div className="moment-row">
        <strong>{task ? titles[task.kind] : "Round complete"}</strong>
        {task && (
          <small>
            {index + 1} of {deck.length}
          </small>
        )}
        <button
          type="button"
          className="moment-close"
          onClick={close}
          aria-label="Close visual practice"
        >
          <X size={18} />
        </button>
      </div>
      {task ? (
        <Question
          key={index}
          {...launch}
          task={task}
          last={index === deck.length - 1}
          advance={(correct) => {
            if (!correct) setMissed([...missed, task]);
            setIndex(index + 1);
          }}
        />
      ) : (
        <>
          <h2 tabIndex={-1} ref={result}>
            {deck.length - missed.length} of {deck.length} correct
          </h2>
          {missed.length > 0 && (
            <p>{missed.map((t) => titles[t.kind]).join(" · ")}</p>
          )}
          <div className="moment-row">
            {missed.length > 0 && (
              <button
                type="button"
                onClick={() => {
                  setDeck(deal(missed));
                  setMissed([]);
                  setIndex(0);
                }}
              >
                <RotateCcw size={16} /> Retry missed
              </button>
            )}
            <button type="button" className="moment-primary" onClick={close}>
              Back to review
            </button>
          </div>
        </>
      )}
    </dialog>
  );
}

export function VisualPractice(props: Launch & { disabled: boolean }) {
  const tasks = useMemo(() => visualExercises(props.cue), [props.cue]);
  const [deck, setDeck] = useState<VisualExercise[]>();
  if (!tasks.length) return null;
  return (
    <>
      <button
        type="button"
        disabled={props.disabled}
        onClick={() => setDeck(deal(tasks))}
      >
        <Crosshair size={16} /> Visual practice
      </button>
      {deck && (
        <Round {...props} tasks={deck} close={() => setDeck(undefined)} />
      )}
    </>
  );
}
