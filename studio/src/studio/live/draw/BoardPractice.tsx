import {
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type PointerEvent,
  type Ref,
} from "react";
import { Check, X } from "lucide-react";
import type { Cue, Region } from "../moment";
import { partsAt } from "../pointTargets";
import { deal, visualExercises } from "../visual";
import { practiceCopy } from "./practiceCopy";
import {
  coordinate,
  findEdge,
  GRID,
  pixelSources,
  SAMPLE,
  visiblePracticeCue,
  type EdgeSample,
} from "./practiceGeometry";
import "./boardPractice.css";

export type PracticeKind = "tap" | "connect" | "edge";
export type PracticeHandle = { respond: (text: string) => boolean };

type Props = {
  kind: PracticeKind;
  cue: Cue;
  video: HTMLVideoElement;
  practiceRef: Ref<PracticeHandle>;
  onClose: () => void;
  onExplain: (question: string) => void;
};

// Use the same evidence as Pause & review. Generated maps include a small
// white margin on each side of the ink. Inset only the candidate boxes used
// for overlap testing so a shared margin doesn't disqualify two clear labels.
function activities(cue: Cue) {
  const visible = visiblePracticeCue(cue);
  const tasks = visualExercises({
    ...visible,
    regions: visible.regions.map((r) => {
      const [l, t, x, y] = r.box;
      const dx = Math.min(0.006, (x - l) * 0.04),
        dy = Math.min(0.006, (y - t) * 0.04);
      return { ...r, box: [l + dx, t + dy, x - dx, y - dy] };
    }),
  });
  const sources = pixelSources(visible);
  return {
    edge: sources.length ? sources : undefined,
    tap: tasks.find((t) => t.kind === "identify"),
    connect: tasks.find((t) => t.kind === "match"),
  };
}

export function practiceKinds(cue: Cue): PracticeKind[] {
  const options = activities(cue);
  return (["edge", "tap", "connect"] as const).filter((kind) => options[kind]);
}

const letters = "ABCDEFGH";
const cellName = (i: number) => letters[i % GRID] + (1 + Math.floor(i / GRID));
const bounds = ({ box: [l, t, r, b] }: Region) => ({
  left: l * 100 + "%",
  top: t * 100 + "%",
  width: (r - l) * 100 + "%",
  height: (b - t) * 100 + "%",
});

function drawPatch(
  video: HTMLVideoElement,
  surface: HTMLCanvasElement,
  ctx: CanvasRenderingContext2D,
  source: Region,
) {
  const [l, t, r, b] = source.box;
  const w = video.videoWidth,
    h = video.videoHeight;
  const sw = (r - l) * w,
    sh = (b - t) * h;
  const side = Math.ceil(Math.max(sw, sh));
  surface.width = surface.height = side;
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, side, side);
  ctx.drawImage(
    video,
    l * w,
    t * h,
    sw,
    sh,
    (side - sw) / 2,
    (side - sh) / 2,
    sw,
    sh,
  );
  const thumb = document.createElement("canvas");
  thumb.width = thumb.height = SAMPLE;
  const small = thumb.getContext("2d");
  if (!small) return;
  small.imageSmoothingQuality = "high";
  small.drawImage(surface, 0, 0, SAMPLE, SAMPLE);
  return findEdge(
    small.getImageData(0, 0, SAMPLE, SAMPLE).data,
    Math.ceil(((side - sw) * SAMPLE) / (2 * side)),
    Math.ceil(((side - sh) * SAMPLE) / (2 * side)),
  );
}

export function BoardPractice(props: Props) {
  return <Round key={props.cue.atMs + "-" + props.kind} {...props} />;
}

function Round({ kind, cue, video, practiceRef, onClose, onExplain }: Props) {
  const copy = practiceCopy(cue.language);
  // Keep letter assignments fixed while voice activity rerenders the tutor.
  const [{ sources, task }] = useState(() => {
    const options = activities(cue);
    const item = kind === "edge" ? undefined : options[kind];
    return {
      sources: kind === "edge" ? options.edge : undefined,
      task: item && deal([item])[0],
    };
  });
  const [patch, setPatch] = useState<EdgeSample>();
  const [ready, setReady] = useState(false);
  const [index, setIndex] = useState(0);
  const [pick, setPick] = useState<number>();
  const [cell, setCell] = useState(0);
  const surface = useRef<HTMLCanvasElement>(null);
  const frame = useRef<HTMLDivElement>(null);
  const expected = task?.expected[index];
  const correct =
    pick !== undefined &&
    (patch
      ? patch.correct.has(pick)
      : !!expected && task?.targets[pick] === expected);
  const more = !!task && index + 1 < task.expected.length;
  const matching = kind === "connect";
  const previous = task?.expected.slice(0, index);
  const next = () => {
    setIndex(index + 1);
    setPick(undefined);
  };
  const explain = () =>
    onExplain(
      kind === "edge"
        ? "Show me how neighboring pixels reveal an edge in this picture. Draw a close-up and explain the contrast."
        : "Show me how to recognize this part of the paused diagram and explain it step by step: " +
            expected?.label,
    );

  useLayoutEffect(() => {
    const canvas = surface.current;
    const ctx = canvas?.getContext("2d");
    if (!ctx || !canvas || !video) return;
    const paint = () => {
      if (
        video.seeking ||
        !video.videoWidth ||
        video.readyState < video.HAVE_CURRENT_DATA
      )
        return;
      try {
        if (sources) {
          let sample: EdgeSample | undefined;
          for (const source of sources) {
            sample = drawPatch(video, canvas, ctx, source);
            if (sample) break;
          }
          setPatch(sample);
          setReady(!!sample);
        } else if (task) {
          canvas.width = video.videoWidth;
          canvas.height = video.videoHeight;
          ctx.drawImage(video, 0, 0);
          setReady(true);
        }
      } catch {
        setReady(false);
      }
    };
    paint();
    video.addEventListener("loadeddata", paint);
    video.addEventListener("seeked", paint);
    return () => {
      video.removeEventListener("loadeddata", paint);
      video.removeEventListener("seeked", paint);
    };
  }, [video, task, sources]);

  function choose(i: number) {
    if (
      !ready ||
      correct ||
      i < 0 ||
      i >= (patch?.colors.length ?? task?.targets.length ?? 0)
    )
      return;
    if (task && previous?.includes(task.targets[i])) return;
    setPick(i);
    if (patch) setCell(i);
  }

  useImperativeHandle(practiceRef, () => ({
    respond(text) {
      const words = text
        .normalize()
        .trim()
        .toLowerCase()
        .replace(/[.!?।]+$/u, "");
      if (
        [
          "skip",
          "skip this",
          "end quiz",
          "close quiz",
          "finish",
          copy.skip.toLowerCase(),
          copy.done.toLowerCase(),
        ].includes(words)
      ) {
        onClose();
        return true;
      }
      if (
        correct &&
        more &&
        ["next", "next label", copy.next.toLowerCase()].includes(words)
      ) {
        next();
        return true;
      }
      if (
        ready &&
        ["explain this", "explain it", copy.explain.toLowerCase()].includes(
          words,
        )
      ) {
        explain();
        return true;
      }
      if (!ready) return false;
      if (patch) {
        const i = coordinate(words);
        if (i === undefined) return false;
        choose(i);
        return true;
      }
      const letter = /^(?:(?:answer|option|spot|choice|विकल्प) )?([a-d])$/.exec(
        words,
      );
      const i = letter ? letters.indexOf(letter[1].toUpperCase()) : -1;
      if (!task?.targets[i]) return false;
      choose(i);
      return true;
    },
  }));

  function move(event: KeyboardEvent<HTMLButtonElement>, i: number) {
    const delta: Record<string, number> = {
      ArrowUp: -GRID,
      ArrowDown: GRID,
      ArrowLeft: -1,
      ArrowRight: 1,
    };
    if (!(event.key in delta)) return;
    event.preventDefault();
    const to = i + delta[event.key];
    if (to < 0 || to >= GRID * GRID) return;
    event.currentTarget.parentElement?.querySelectorAll("button")[to]?.focus();
    setCell(to);
  }

  const start = useRef<{ x: number; y: number } | undefined>(undefined);
  function drag(event: PointerEvent<HTMLButtonElement>) {
    if (
      !start.current ||
      !event.currentTarget.hasPointerCapture(event.pointerId)
    )
      return;
    event.currentTarget.style.transform =
      "translate(" +
      (event.clientX - start.current.x) +
      "px," +
      (event.clientY - start.current.y) +
      "px)";
  }
  function drop(event: PointerEvent<HTMLButtonElement>) {
    event.currentTarget.style.transform = "";
    if (!start.current) return;
    start.current = undefined;
    if (event.type !== "pointerup" || !frame.current || !task) return;
    const part = partsAt(
      task.targets,
      frame.current.getBoundingClientRect(),
      event.clientX,
      event.clientY,
    )[0];
    if (part) choose(task.targets.indexOf(part));
  }

  return (
    <section className="bp" aria-label="Board practice" lang={cue.language}>
      <div className="bp-body">
        <div className="bp-prompt">
          <h2>{copy[kind]}</h2>
          <p aria-live="polite" dir="auto">
            {!ready
              ? copy.missing
              : correct
                ? patch
                  ? copy.edgeWin
                  : copy.right
                : pick !== undefined && kind !== "tap"
                  ? matching
                    ? copy.connectHint
                    : copy.edgeHint
                  : matching
                    ? copy.connectHelp
                    : patch
                      ? copy.edgeHelp
                      : expected?.label}
          </p>
          {matching && ready && (
            <button
              type="button"
              className="bp-label"
              disabled={correct}
              onPointerDown={(e) => {
                if (!e.isPrimary || e.button !== 0) return;
                start.current = { x: e.clientX, y: e.clientY };
                e.currentTarget.setPointerCapture(e.pointerId);
              }}
              onPointerMove={drag}
              onPointerUp={drop}
              onLostPointerCapture={drop}
              onPointerCancel={drop}
              onClick={() =>
                frame.current
                  ?.querySelector<HTMLButtonElement>("button:enabled")
                  ?.focus({ preventScroll: true })
              }
            >
              {expected?.label}
            </button>
          )}
        </div>
        <div className="bp-activity" hidden={!ready}>
          <div className={patch ? "bp-pixels" : "bp-picture"} ref={frame}>
            <div className="bp-photo">
              <canvas
                ref={surface}
                role="img"
                aria-label={
                  sources
                    ? "Detail from the paused lesson"
                    : "Paused lesson diagram"
                }
              />
              {patch && (
                <span
                  className="bp-patch"
                  style={{
                    left: patch.x * 100 + "%",
                    top: patch.y * 100 + "%",
                    width: (100 * GRID) / SAMPLE + "%",
                  }}
                />
              )}
              {task?.targets.map((r, i) => {
                const done = previous?.includes(r) || (correct && pick === i);
                const wrong = pick === i && !correct;
                return (
                  <button
                    key={r.id}
                    type="button"
                    aria-label={"Spot " + letters[i]}
                    disabled={!!done || correct}
                    style={bounds(r)}
                    className={
                      "bp-target" + (matching && !done ? " bp-cover" : "")
                    }
                    data-result={done ? "right" : wrong ? "wrong" : undefined}
                    onClick={() => choose(i)}
                  >
                    <b>
                      {letters[i]}
                      {done ? (
                        <Check size={14} />
                      ) : wrong ? (
                        <X size={14} />
                      ) : null}
                    </b>
                  </button>
                );
              })}
            </div>
            {patch && (
              <>
                <svg
                  className="bp-arrow"
                  viewBox="0 0 110 64"
                  aria-hidden="true"
                >
                  <path d="M5 10 Q64 10 100 52 M80 50 L101 53 97 32" />
                </svg>
                <div className="bp-grid" role="group" aria-label="Pixel grid">
                  {patch.colors.map((color, i) => (
                    <button
                      type="button"
                      key={i}
                      className="bp-cell"
                      aria-label={"Square " + cellName(i)}
                      data-column={letters[i % GRID]}
                      data-row={1 + Math.floor(i / GRID)}
                      tabIndex={i === cell ? 0 : -1}
                      onKeyDown={(event) => move(event, i)}
                      onClick={() => choose(i)}
                      data-result={
                        pick === i ? (correct ? "right" : "wrong") : undefined
                      }
                      style={{ backgroundColor: color }}
                    >
                      {pick === i && (correct ? <Check /> : <X />)}
                    </button>
                  ))}
                </div>
              </>
            )}
          </div>
        </div>
        <div className="bp-actions">
          {pick !== undefined && !correct && kind === "tap" && (
            <span role="status">{copy.tapHint}</span>
          )}
          {pick !== undefined && !correct && (
            <button type="button" onClick={explain}>
              {copy.explain}
            </button>
          )}
          {correct && more && (
            <button type="button" onClick={next}>
              {copy.next}
            </button>
          )}
          <button type="button" onClick={onClose}>
            {correct && !more ? copy.done : copy.skip}
          </button>
        </div>
      </div>
    </section>
  );
}
