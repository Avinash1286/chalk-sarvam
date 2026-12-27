export type Ink = {
  kind:
    "line" | "arrow" | "curve" | "shape" | "contour" | "box" | "oval" | "text";
  color: "ink" | "blue" | "red" | "green" | "gold" | "purple";
  points: number[];
  text: string;
};
export type LiveStep = { heading: string; say: string; draw: Ink[] };
