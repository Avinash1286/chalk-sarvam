import {
  lazy,
  Suspense,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { Play, RotateCcw, Square, X, Presentation } from "lucide-react";
import { readCue } from "../api";
import type { LessonSession } from "./lesson";
import type { LessonLine, TeachBackResult } from "./teachBack";
import { Tutor } from "./Tutor";
import { clock, type Cue, type Pause } from "./moment";
import { LiveSound } from "./sound";
import { Point } from "./Point";
import { VisualPractice } from "./VisualPractice";
import type { VisualAttempt } from "./visual";
import "./moment.css";
import "./draw/dialog.css";

const DrawTutor = lazy(async () => {
  Object.assign(window, { EXCALIDRAW_ASSET_PATH: "/whiteboard/" });
  return import("./draw/DrawTutor");
});

export type ReviewMode = "review" | "ask" | "teach";

// A tab may be revisited before or after the video advances. Keep the last
// board mounted, but only allow interaction with the current bookmark.
function useCue(job: string, atMs: number, active = true) {
  const [loaded, setLoaded] = useState<{ atMs: number; cue: Cue }>();
  const [error, setError] = useState(false);
  const [attempt, retry] = useState(0);
  const current = loaded?.atMs === atMs;
  useEffect(() => {
    if (!active || current) return;
    const controller = new AbortController();
    const { signal } = controller;
    setError(false);
    readCue(job, atMs, signal)
      .then((cue) => {
        if (!signal.aborted) setLoaded({ atMs, cue });
      })
      .catch(() => {
        if (!signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [job, atMs, active, current, attempt]);
  const loading = current ? null : error ? (
    <p role="alert">
      Couldn’t load this moment.{" "}
      <button type="button" onClick={() => retry((n) => n + 1)}>
        Try again
      </button>
    </p>
  ) : (
    <p role="status">Finding your place…</p>
  );
  return { cue: loaded?.cue, current, loading };
}

export function InlineTutor({
  active,
  jobId,
  pause,
  session,
  leave,
  onTeachBack,
}: {
  active: boolean;
  jobId: string;
  pause: Pause;
  session: LessonSession;
  leave: (resume: boolean) => void;
  onTeachBack?: (result: TeachBackResult) => void;
}) {
  const { cue, current, loading } = useCue(jobId, pause.atMs, active);
  const [sound] = useState(() => new LiveSound());
  useLayoutEffect(() => () => sound.close(), [sound, active]);
  const ready = current && cue?.tutor === true;
  const pending = (
    <div className="dl-opening">
      {loading || (
        <p role="status">
          {cue?.tutor
            ? "Opening the whiteboard…"
            : "Live tutoring is unavailable for this lesson."}
        </p>
      )}
      <button type="button" onClick={() => leave(true)}>
        Continue from {clock(pause.time)}
      </button>
      <button
        type="button"
        aria-label="Close and stay paused"
        onClick={() => leave(false)}
      >
        <X size={18} />
      </button>
    </div>
  );
  return (
    <div className="dl-inline">
      {!ready && pending}
      {cue?.tutor && (
        <Suspense fallback={ready ? pending : null}>
          <DrawTutor
            active={active && ready}
            session={session}
            jobId={jobId}
            cue={cue}
            video={pause.video}
            sound={sound}
            leave={leave}
            onTeachBack={onTeachBack}
          />
        </Suspense>
      )}
    </div>
  );
}

export function Moment({
  mode,
  sound,
  onTeachBack,
  session,
  jobId,
  pause,
  leave,
  replaying,
  onVisualAttempt,
}: {
  mode: Exclude<ReviewMode, "ask">;
  sound: LiveSound;
  onTeachBack?: (result: TeachBackResult) => void;
  session: LessonSession;
  jobId: string;
  pause: Pause;
  leave: (resume: boolean) => void;
  replaying: { current: boolean };
  onVisualAttempt?: (result: VisualAttempt) => void;
}) {
  const { cue, loading } = useCue(jobId, pause.atMs);
  const [playing, setPlaying] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const teaching = mode === "teach";
  useLayoutEffect(() => {
    const panel = dialog.current;
    if (!panel) return;
    panel.showModal();
    return () => panel.close();
  }, []);
  const [blocked, setBlocked] = useState(false);
  const frame = useRef(0);
  const returnTo = useRef<HTMLElement | null>(null);
  const { video, atMs } = pause;

  useEffect(
    () => () => {
      cancelAnimationFrame(frame.current);
      replaying.current = false;
    },
    [replaying],
  );

  function stop() {
    cancelAnimationFrame(frame.current);
    replaying.current = false;
    setPlaying(false);
    pause.restore();
    const button = returnTo.current;
    returnTo.current = null;
    if (button)
      frame.current = requestAnimationFrame(() => {
        if (button.isConnected) button.focus();
      });
  }
  function replay(source?: LessonLine) {
    if (playing) return stop();
    if (!cue) return;
    if (source) {
      const button = document.activeElement;
      returnTo.current = button instanceof HTMLElement ? button : null;
    }
    const end = source
      ? source.endMs / 1000
      : Math.min(cue.endMs / 1000, pause.time);
    video.currentTime = (source?.atMs ?? cue.startMs) / 1000;
    setPlaying(true);
    setBlocked(false);
    replaying.current = true;
    const tick = () => {
      if (
        video.currentTime >= end ||
        video.ended ||
        video.paused ||
        document.hidden
      )
        stop();
      else frame.current = requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
    void video.play().catch(() => {
      if (replaying.current) {
        stop();
        setBlocked(true);
      }
    });
  }
  const quote = cue?.phrase || cue?.history.at(-1) || cue?.previousPhrase;
  const resume = (
    <button
      type="button"
      className="moment-primary"
      onClick={() => leave(true)}
    >
      <Play size={14} /> Continue from {clock(pause.time)}
    </button>
  );
  if (teaching) {
    const title = "Teach back";
    return (
      <dialog
        ref={dialog}
        className="moment chalk-dialog teach-dialog"
        aria-label={title}
        onCancel={(event) => {
          event.preventDefault();
          leave(false);
        }}
      >
        <header className="moment-row tutor-bar">
          <Presentation size={19} />
          <h2>{title}</h2>
          {resume}
          <button
            type="button"
            className="moment-close"
            aria-label="Close and stay paused"
            onClick={() => leave(false)}
          >
            <X size={18} />
          </button>
        </header>
        {loading}
        {cue &&
          (!cue.tutor ? (
            <p role="status">Live tutoring is unavailable for this lesson.</p>
          ) : (
            <div className="tutor-body">
              {playing && (
                <div className="tutor-replay">
                  <Point video={video} regions={[]} replay />
                  <button type="button" onClick={stop}>
                    <Square size={14} /> Stop replay
                  </button>
                </div>
              )}
              <div hidden={playing} className="tutor-session">
                {blocked && (
                  <p role="status">Replay unavailable. Your place is saved.</p>
                )}
                <Tutor
                  teachBack={{ onResult: onTeachBack, replay }}
                  session={session}
                  jobId={jobId}
                  cue={cue}
                  video={video}
                  sound={sound}
                />
              </div>
            </div>
          ))}
      </dialog>
    );
  }
  return (
    <section className="moment" aria-label="Lesson review">
      <div className="moment-row">
        <span className="moment-time">{clock(pause.time)}</span>
        <strong>
          {cue?.heading || (cue ? "Scene " + cue.scene : "Lesson paused")}
        </strong>
        {cue && (
          <VisualPractice
            cue={cue}
            video={video}
            disabled={playing}
            onVisualAttempt={onVisualAttempt}
          />
        )}
        <button
          type="button"
          className="moment-close"
          aria-label="Close review and stay paused"
          onClick={() => leave(false)}
        >
          <X size={17} />
        </button>
      </div>
      {loading}
      {cue && (
        <div role="status">
          {quote ? (
            <p lang={cue.language} dir="auto">
              {quote}
            </p>
          ) : (
            <p>No narration is available at this point.</p>
          )}
          {blocked && <p>Replay unavailable. Your place is saved.</p>}
        </div>
      )}
      {cue && cue.history.length > (cue.phrase ? 0 : 1) && (
        <details>
          <summary>Earlier in this scene</summary>
          <p lang={cue.language} dir="auto">
            {cue.history.slice(0, cue.phrase ? undefined : -1).join(" ")}
          </p>
        </details>
      )}
      <div className="moment-row">
        {(playing || (cue?.phrase && atMs - cue.startMs > 150)) && (
          <button type="button" onClick={() => replay()}>
            {playing ? (
              <>
                <Square size={14} /> Stop replay
              </>
            ) : (
              <>
                <RotateCcw size={15} /> Replay to here
              </>
            )}
          </button>
        )}
        {resume}
      </div>
    </section>
  );
}
