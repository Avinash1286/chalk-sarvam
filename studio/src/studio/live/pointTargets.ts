import type { Region } from "./moment";

// The map uses normalized scene coordinates. Re-read the frame on each tap so
// scrolling, resizing and high-DPI touchscreens use the same hit test.
export function partsAt(
  regions: Region[],
  frame: Pick<DOMRect, "left" | "top" | "width" | "height">,
  clientX: number,
  clientY: number,
) {
  if (!frame.width || !frame.height) return [];
  const x = (clientX - frame.left) / frame.width;
  const y = (clientY - frame.top) / frame.height;
  return regions.filter(
    ({ box: [l, t, r, b] }) => l <= x && x <= r && t <= y && y <= b,
  );
}

export function describePart({ kind, box: [l, t, r, b] }: Region) {
  const horizontal = (l + r) / 2;
  const vertical = (t + b) / 2;
  const row = vertical < 1 / 3 ? "top" : vertical > 2 / 3 ? "bottom" : "middle";
  const column =
    horizontal < 1 / 3 ? "left" : horizontal > 2 / 3 ? "right" : "center";
  const position =
    row === "middle" && column === "center" ? "center" : row + " " + column;
  return (kind === "graphic" ? "Drawing" : "Label") + " · " + position;
}
