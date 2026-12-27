import type { Ink, LiveStep } from "./types.ts";

export const width = 1000;
export const height = 600;
type Point = [number, number];
type Measure = (
  text: string,
  size: number,
) => { width: number; ascent: number; descent: number };
type Box = { x: number; y: number; w: number; h: number };

const clamp = (n: number, low: number, high: number) =>
  Math.max(low, Math.min(high, n));
const distance = (a: Point, b: Point) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const slope = (a: number, b: number) => (a * b > 0 ? (2 * a * b) / (a + b) : 0);
const onBoard = (value: number, index: number) =>
  Number.isFinite(value) && value >= 0 && value <= (index % 2 ? height : width);

// Bound each axis between its neighboring landmarks, even across unequal
// segments. This keeps closed contours smooth without inventing new peaks.
function smooth(points: Point[], closed: boolean) {
  const n = points.length;
  const at = (i: number) => points[closed ? (i + n) % n : clamp(i, 0, n - 1)];
  const path: Point[] = [];
  for (let i = 0; i < (closed ? n : n - 1); i++) {
    const a = at(i - 1),
      b = at(i),
      c = at(i + 1),
      d = at(i + 2);
    const count = clamp(Math.ceil(distance(b, c) / 7), 4, 48);
    for (let j = 0; j < count; j++) {
      const t = j / count,
        u = 1 - t;
      const axis = (k: number) => {
        const v = c[k] - b[k];
        return (
          b[k] +
          t * t * (3 - 2 * t) * v +
          t * u * u * slope(b[k] - a[k], v) -
          t * t * u * slope(v, d[k] - c[k])
        );
      };
      path.push([axis(0), axis(1)]);
    }
  }
  if (!closed) path.push(at(n - 1));
  return path;
}

function arrowTip(path: Point[]) {
  const a = path.at(-2)!,
    b = path.at(-1)!;
  const length = distance(a, b);
  const scale = Math.min(0.45, 22 / length);
  const dx = (b[0] - a[0]) * scale,
    dy = (b[1] - a[1]) * scale;
  return [
    [b[0] - dx - dy * 0.44, b[1] - dy + dx * 0.44],
    b,
    [b[0] - dx + dy * 0.44, b[1] - dy - dx * 0.44],
  ] as Point[];
}

function stroke({ kind, color, points }: Ink) {
  if (
    kind === "text" ||
    !points.every(onBoard) ||
    points.length < 4 ||
    points.length % 2
  )
    return;
  const closed = ["box", "oval", "shape", "contour"].includes(kind);
  let path: Point[] = [];
  if (kind === "box" || kind === "oval") {
    const [x, y, r, b] = points;
    if (r <= x || b <= y) return;
    if (kind === "box")
      path = [
        [x, y],
        [r, y],
        [r, b],
        [x, b],
      ];
    else {
      for (let i = 0; i < 96; i++) {
        const angle = Math.PI * (i / 48 - 0.5);
        path.push([
          (x + r + (r - x) * Math.cos(angle)) / 2,
          (y + b + (b - y) * Math.sin(angle)) / 2,
        ]);
      }
    }
  } else {
    for (let i = 0; i < points.length; i += 2) {
      const p: Point = [points[i], points[i + 1]];
      if (!path.length || distance(path.at(-1)!, p) > 0.01) path.push(p);
    }
    if (closed && distance(path[0], path.at(-1)!) < 0.01) path.pop();
    if (path.length < (closed ? 3 : 2)) return;
    if (kind === "curve" || kind === "contour") path = smooth(path, closed);
  }
  if (closed) path.push(path[0]);
  const cumulative = [0];
  for (let i = 1; i < path.length; i++)
    cumulative.push(cumulative[i - 1] + distance(path[i - 1], path[i]));
  return {
    color,
    path,
    cumulative,
    length: cumulative.at(-1)!,
    closed,
    tip: kind === "arrow" ? arrowTip(path) : undefined,
  };
}

type Stroke = NonNullable<ReturnType<typeof stroke>>;

// Each stroke advances by arc length. A dense curve and a two-point line
// therefore progress at the same speed. No new path timers on pause/seek.
export function visiblePath(stroke: Stroke, traveled: number) {
  const { path, cumulative, length } = stroke;
  // Accumulating and subtracting preceding strokes may leave a small
  // round-off error. The last arrowhead and fill must still be painted.
  if (traveled >= length - 1e-7) return path;
  if (!(traveled > 0)) return [];
  let i = 1;
  while (cumulative[i] < traveled) i++;
  const a = path[i - 1],
    b = path[i];
  const t =
    (traveled - cumulative[i - 1]) / (cumulative[i] - cumulative[i - 1]);
  const out = path.slice(0, i);
  out.push([a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])]);
  return out;
}

function lettering(text: string, size: number, measure: Measure) {
  const lines: string[] = [];
  let line = "";
  for (const word of text.trim().split(/\s+/)) {
    const next = line ? line + " " + word : word;
    if (line && measure(next, size).width > 370) {
      lines.push(line);
      line = word;
    } else line = next;
  }
  lines.push(line);
  const metric = lines.map((s) => measure(s, size));
  const ascent = Math.max(...metric.map((m) => m.ascent));
  const descent = Math.max(...metric.map((m) => m.descent));
  const lineHeight = Math.max(size * 1.18, ascent + descent + 6);
  return {
    lines,
    size,
    ascent,
    lineHeight,
    w: Math.min(
      width - 32,
      Math.ceil(Math.max(...metric.map((m) => m.width))) + 8,
    ),
    h: Math.ceil(ascent + descent + (lines.length - 1) * lineHeight) + 8,
  };
}

// Coarse occupancy grid for rapid label placement. Mark edges and arrowheads,
// leaving shape interiors available to name the objects they enclose.
const cell = 5,
  columns = width / cell;
function mark(occupied: Uint8Array, path: Point[]) {
  for (let i = 1; i < path.length; i++) {
    const a = path[i - 1],
      b = path[i];
    const n = Math.max(1, Math.ceil(distance(a, b) / 3));
    for (let j = 0; j <= n; j++) {
      const x = Math.floor((a[0] + ((b[0] - a[0]) * j) / n) / cell);
      const y = Math.floor((a[1] + ((b[1] - a[1]) * j) / n) / cell);
      if (x >= 0 && x < columns && y >= 0 && y < height / cell)
        occupied[y * columns + x] = 1;
    }
  }
}

function touches(occupied: Uint8Array, { x, y, w, h }: Box) {
  for (
    let j = Math.floor((y - 6) / cell);
    j < Math.ceil((y + h + 6) / cell);
    j++
  )
    for (
      let i = Math.floor((x - 6) / cell);
      i < Math.ceil((x + w + 6) / cell);
      i++
    )
      if (occupied[j * columns + i]) return true;
  return false;
}

function place(
  ink: Ink,
  measure: Measure,
  occupied: Uint8Array,
  labels: Box[],
) {
  const [cx, cy] = ink.points;
  let best: (Box & ReturnType<typeof lettering>) | undefined;
  let score = Infinity;
  for (const size of [34, 28, 23]) {
    const penalty = (34 - size) * 4;
    if (score <= penalty) break;
    const style = lettering(ink.text, size, measure);
    const { w, h } = style;
    const px = clamp(cx - w / 2, 12, width - 12 - w),
      py = clamp(cy - h / 2, 12, height - 12 - h);
    // Check nearby positions first. Direction count stays bounded even
    // for a completely inked board. Losing an anchor is less expensive
    // than crossing a stroke, and crossing a label costs the most.
    for (
      let radius = 0;
      radius + penalty < score && radius < 1200;
      radius += 16
    ) {
      const n = radius ? 16 : 1;
      for (let i = 0; i < n; i++) {
        const angle = (i * Math.PI) / 8;
        const x = clamp(px + radius * Math.cos(angle), 12, width - 12 - w);
        const y = clamp(py + radius * Math.sin(angle), 12, height - 12 - h);
        let cost = Math.hypot(x + w / 2 - cx, y + h / 2 - cy) + penalty;
        if (cost >= score) continue;
        if (
          labels.some(
            (l) =>
              l.x < x + w + 8 &&
              l.x + l.w > x - 8 &&
              l.y < y + h + 8 &&
              l.y + l.h > y - 8,
          )
        )
          cost += 3000;
        if (cost >= score) continue;
        if (touches(occupied, { x, y, w, h })) cost += 1300;
        if (cost < score) {
          best = { x, y, ...style };
          score = cost;
        }
      }
    }
  }
  const box = best!;
  const origin: Point = [cx, cy];
  const corner: Point = [
    clamp(cx, box.x, box.x + box.w),
    clamp(cy, box.y, box.y + box.h),
  ];
  const leader = distance(corner, origin) > 26 ? [origin, corner] : undefined;
  if (leader) mark(occupied, leader);
  labels.push(box);
  return { ...box, color: ink.color, leader };
}

export function layoutBoard(steps: readonly LiveStep[], measure: Measure) {
  const occupied = new Uint8Array(columns * (height / cell));
  const labels: Box[] = [];
  const seen = new Set<string>();
  // Each step sees only its own and earlier ink. Streaming another step
  // cannot displace a label or shift the camera over an earlier explanation.
  return steps.map((step) => {
    const additions = step.draw.filter((d) => {
      const key = JSON.stringify([
        d.kind,
        d.points,
        d.kind === "text" ? d.text.trim() : d.color,
      ]);
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    const strokes = additions.map(stroke).filter((s) => s !== undefined);
    for (const s of strokes) {
      mark(occupied, s.path);
      if (s.tip) mark(occupied, s.tip);
    }
    const text = additions
      .filter(
        (d) =>
          d.kind === "text" &&
          d.text.trim().length &&
          d.points.length === 2 &&
          d.points.every(onBoard),
      )
      .map((d) => place(d, measure, occupied, labels));
    return {
      strokes,
      text,
      length: strokes.reduce((sum, s) => sum + s.length, 0),
    };
  });
}
