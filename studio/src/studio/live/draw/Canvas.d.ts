import type { ReactElement, Ref } from "react";
import type { ExcalidrawElement } from "@excalidraw/excalidraw/element/types";
import type { Ink } from "../types";

export type DrawColor =
  "ink" | "blue" | "green" | "violet" | "gray" | "red" | "gold" | "purple";
export type DrawCommand =
  | ["text", number, number, string, DrawColor]
  | ["box" | "oval", number, number, number, number, DrawColor]
  | [
      "line" | "dashed" | "arrow" | "curve" | "contour" | "shape",
      DrawColor,
      ...number[],
    ];

export type Step = {
  title?: string;
  heading?: string;
  say: string;
  draw: (DrawCommand | Ink)[];
  targets?: string[];
  extend?: boolean;
};
export type Plan = {
  turnId: string;
  title?: string;
  base?: BoardSnapshot | null;
  /** Archived ink, including edits and the camera at interruption. */
  still?: BoardSnapshot | null;
  steps: Step[];
};
export type Frame = { index: number; f: number };
type Box = { left: number; top: number; right: number; bottom: number };
export type BoardSelection = { id: string; text: string };
export type BoardMark = {
  id: string;
  kind: string;
  text?: string;
  color?: DrawColor;
  direction?: string;
  x: number;
  y: number;
  w: number;
  h: number;
};
export type BoardContext = {
  title: string;
  focus: string;
  marks: BoardMark[];
};
/** Only context is sent to the tutor. Edits, files and paths stay in the tab. */
export type BoardSnapshot = {
  context: BoardContext;
  elements: readonly ExcalidrawElement[];
  boxes: Box[];
  bounds: Box;
  view?: Box;
  ids: Map<string, ExcalidrawElement>;
};
export type BoardHandle = {
  snapshot(
    question: string,
    selection?: BoardSelection | null,
  ): BoardSnapshot | null;
};
export default function Canvas(props: {
  plan: Plan | null;
  frame: Frame;
  editing: boolean;
  ready: (ready: boolean) => void;
  onLabel?: (text: string, id: string) => void;
  boardRef: Ref<BoardHandle>;
  lang?: string;
}): ReactElement;
