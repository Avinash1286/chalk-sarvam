import { useEffect, useRef, useState } from "react";
import { Play, RotateCcw, Square, X } from "lucide-react";
import { readCue } from "../api";
import type { LessonSession } from "./lesson";
import { Tutor } from "./Tutor";
import { clock, type Cue, type Pause, type Region } from "./moment";
import { Point } from "./Point";
import "./moment.css";

export function Moment({
  session,
  jobId,
  pause,
  leave,
  replaying,
}: {
  session: LessonSession;
  jobId: string;
  pause: Pause;
  leave: (resume: boolean) => void;
  replaying: { current: boolean };
}) {
  const [cue, setCue] = useState<Cue>();
  const [error, setError] = useState(false);
  const [attempt, retry] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [selected, point] = useState<Region>();
  const [blocked, setBlocked] = useState(false);
  const frame = useRef(0);
  const { video, atMs } = pause;

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setError(false);
    readCue(jobId, atMs, signal)
      .then((data) => {
        if (!signal.aborted) setCue(data);
      })
      .catch(() => {
        if (!signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [jobId, atMs, attempt]);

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
  }
  function replay() {
    if (playing) return stop();
    if (!cue) return;
    const end = Math.min(cue.endMs / 1000, pause.time);
    video.currentTime = cue.startMs / 1000;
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
  const quote = cue?.phrase || cue?.history.at(-1);
  return (
    <section className="moment" aria-label="Lesson review">
      <div className="moment-row">
        <span className="moment-time">{clock(pause.time)}</span>
        <strong>
          {cue?.heading || (cue ? "Scene " + cue.scene : "Lesson paused")}
        </strong>
        <button
          type="button"
          className="moment-close"
          aria-label="Close review and stay paused"
          onClick={() => leave(false)}
        >
          <X size={17} />
        </button>
      </div>
      <div role="status">
        {error ? (
          <p>
            Couldn’t load this moment.{" "}
            <button type="button" onClick={() => retry((n) => n + 1)}>
              Try again
            </button>
          </p>
        ) : !cue ? (
          <p>Finding your place…</p>
        ) : quote ? (
          <p lang={cue.language} dir="auto">
            {quote}
          </p>
        ) : (
          <p>No narration is available at this point.</p>
        )}
        {blocked && <p>Replay unavailable. Your place is saved.</p>}
      </div>
      {cue && cue.history.length > (cue.phrase ? 0 : 1) && (
        <details>
          <summary>Earlier in this scene</summary>
          <p lang={cue.language} dir="auto">
            {cue.history.slice(0, cue.phrase ? undefined : -1).join(" ")}
          </p>
        </details>
      )}
      {cue?.tutor && (
        <div inert={playing}>
          {!playing && (
            <Point
              video={video}
              regions={cue.regions}
              selected={selected}
              onSelect={point}
              locked={busy}
            />
          )}
          <Tutor
            session={session}
            jobId={jobId}
            cue={cue}
            onBusy={setBusy}
            selected={selected}
          />
        </div>
      )}
      <div className="moment-row">
        {cue?.phrase && atMs - cue.startMs > 150 && (
          <button type="button" disabled={busy} onClick={replay}>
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
        <button
          type="button"
          className="moment-primary"
          onClick={() => leave(true)}
        >
          <Play size={14} /> Continue from {clock(pause.time)}
        </button>
      </div>
    </section>
  );
}
