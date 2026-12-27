import { useLayoutEffect, useRef, useState } from "react";
import { height, layoutBoard, visiblePath, width } from "./geometry";
import type { Ink, LiveStep } from "./types";
import "./board.css";

const colors: Record<Ink["color"], string> = {
  ink: "#17233b",
  blue: "#175bbc",
  red: "#b63146",
  green: "#087559",
  gold: "#985402",
  purple: "#713ebc",
};
const font = (size: number) =>
  "600 " +
  size +
  'px "Segoe Print", "Chalkboard SE", "Comic Sans MS", "Nirmala UI", system-ui, sans-serif';
type BoardLayout = ReturnType<typeof layoutBoard>;

function layout(ctx: CanvasRenderingContext2D, steps: readonly LiveStep[]) {
  return layoutBoard(steps, (line, size) => {
    ctx.font = font(size);
    const m = ctx.measureText(line);
    return {
      width: Math.max(
        m.width,
        m.actualBoundingBoxLeft + m.actualBoundingBoxRight,
      ),
      ascent: m.actualBoundingBoxAscent,
      descent: m.actualBoundingBoxDescent,
    };
  });
}

function paint(
  ctx: CanvasRenderingContext2D,
  scene: BoardLayout,
  index: number,
  progress: number,
) {
  const path = (points: [number, number][]) => {
    ctx.beginPath();
    ctx.moveTo(...points[0]);
    for (let i = 1; i < points.length; i++) ctx.lineTo(...points[i]);
  };
  ctx.clearRect(0, 0, width, height);
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  const visible = scene.slice(0, Math.max(0, index + 1));
  for (const [i, step] of visible.entries()) {
    let remaining = step.length * (index === i ? progress : 1);
    for (const s of step.strokes) {
      if (remaining <= 0) break;
      const points = visiblePath(s, remaining);
      const done = points === s.path;
      path(points);
      const marker = colors[s.color];
      if (done && s.closed) {
        ctx.closePath();
        ctx.fillStyle = marker + "19";
        ctx.globalCompositeOperation = "destination-over";
        ctx.fill();
        ctx.globalCompositeOperation = "source-over";
      }
      ctx.strokeStyle = marker;
      ctx.lineWidth = 4.5;
      ctx.stroke();
      if (done && s.tip) {
        path(s.tip);
        ctx.stroke();
      }
      remaining -= s.length;
    }
  }

  // Leaders sit below the lettering. The white halo protects existing words
  // from crossing paths even if a later step adds ink through the same area.
  ctx.setLineDash([4, 6]);
  ctx.lineWidth = 2;
  for (const step of visible) {
    for (const label of step.text) {
      if (!label.leader) continue;
      path(label.leader);
      ctx.strokeStyle = colors[label.color];
      ctx.stroke();
    }
  }
  ctx.setLineDash([]);
  ctx.textAlign = "center";
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 6;
  for (const step of visible) {
    for (const label of step.text) {
      ctx.font = font(label.size);
      ctx.fillStyle = colors[label.color];
      const x = label.x + label.w / 2;
      let y = label.y + label.ascent + 4;
      for (const line of label.lines) {
        ctx.strokeText(line, x, y, label.w - 8);
        ctx.fillText(line, x, y, label.w - 8);
        y += label.lineHeight;
      }
    }
  }
}

export function Board({
  steps,
  index,
  progress,
  lang,
}: {
  steps: readonly LiveStep[];
  index: number;
  progress: number;
  lang?: string;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const scene = useRef<BoardLayout>([]);
  const [unavailable, setUnavailable] = useState(false);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext("2d");
    if (!ctx) {
      setUnavailable(true);
      return;
    }
    scene.current = layout(ctx, steps);
  }, [steps]);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(2, 0, 0, 2, 0, 0);
    const reduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    paint(
      ctx,
      scene.current,
      index,
      reduced ? 1 : Math.max(0, Math.min(1, progress || 0)),
    );
  }, [steps, index, progress]);

  const description = steps
    .slice(0, Math.max(0, index + 1))
    .map((s) =>
      [
        s.heading,
        s.say,
        ...s.draw.filter((d) => d.kind === "text").map((d) => d.text),
      ].join(" "),
    )
    .join(" ");
  if (unavailable) return <p lang={lang}>{description}</p>;
  return (
    <canvas
      className="chalk-live-board"
      ref={ref}
      width={width * 2}
      height={height * 2}
      role="img"
      aria-label={description || "Live whiteboard"}
      lang={lang}
    >
      {description}
    </canvas>
  );
}
