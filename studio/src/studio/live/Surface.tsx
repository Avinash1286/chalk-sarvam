import {
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ComponentProps,
} from "react";
import {
  CaptureUpdateAction,
  convertToExcalidrawElements,
  Excalidraw,
  FONT_FAMILY,
} from "@excalidraw/excalidraw";
import type {
  ExcalidrawImperativeAPI,
  NormalizedZoomValue,
} from "@excalidraw/excalidraw/types";
import type { ExcalidrawLinearElement } from "@excalidraw/excalidraw/element/types";
import type { Board } from "./Board";
import type { LiveStep } from "./types";
import { height, layoutBoard, visiblePath, width } from "./geometry";
import "@excalidraw/excalidraw/index.css";
import "./surface.css";

const colors = {
  ink: ["#292640", "#f4f3fa"],
  blue: ["#2058aa", "#cce8ff"],
  red: ["#bf3047", "#ffd5cf"],
  green: ["#097352", "#c1f1d8"],
  gold: ["#955907", "#ffe697"],
  purple: ["#603ab9", "#e2d9ff"],
};
type Path = [number, number][];
type Skeleton = NonNullable<
  Parameters<typeof convertToExcalidrawElements>[0]
>[number];
type Element = ReturnType<typeof convertToExcalidrawElements>[number];
type Group = ReturnType<typeof layoutBoard>[number];
const local = (path: Path) =>
  path.map(([x, y]) => [
    x - path[0][0],
    y - path[0][1],
  ]) as ExcalidrawLinearElement["points"];

function line(
  path: Path,
  color: string,
  arrow = false,
  fill = "transparent",
): Skeleton {
  return {
    type: arrow ? "arrow" : "line",
    x: path[0][0],
    y: path[0][1],
    points: local(path),
    endArrowhead: arrow ? "arrow" : null,
    strokeColor: color,
    strokeWidth: 3.6,
    roughness: 0,
    fillStyle: "solid",
    backgroundColor: fill,
  };
}

function convert(group: Group) {
  const commands: Skeleton[] = group.strokes.map((s) => {
    const [stroke, fill] = colors[s.color];
    return line(s.path, stroke, !!s.tip, s.closed ? fill : undefined);
  });
  for (const text of group.text) {
    const strokeColor = colors[text.color][0];
    if (text.leader)
      commands.push({
        ...line(text.leader, strokeColor),
        strokeWidth: 1.6,
        strokeStyle: "dashed",
      });
    commands.push({
      type: "text",
      text: text.lines.join("\n"),
      fontSize: text.size,
      fontFamily: FONT_FAMILY.Virgil,
      strokeColor,
      textAlign: "center",
      x: text.x + text.w / 2,
      y: text.y + text.h / 2,
    });
  }
  const elements = convertToExcalidrawElements(commands);
  // Center the measured text including Indic glyphs rendered by the OS fallback.
  let j = group.strokes.length;
  for (const label of group.text) {
    if (label.leader) j++;
    const el = elements[j];
    if (el?.type === "text")
      elements[j] = {
        ...el,
        x: label.x + (label.w - el.width) / 2,
        y: label.y + (label.h - el.height) / 2,
      };
    j++;
  }
  return { ...group, elements };
}

function build(steps: readonly LiveStep[]) {
  const ctx = document.createElement("canvas").getContext("2d")!;
  return layoutBoard(steps, (text, size) => {
    ctx.font = size + "px Virgil, sans-serif";
    const m = ctx.measureText(text);
    return {
      width: Math.max(
        m.width,
        m.actualBoundingBoxLeft + m.actualBoundingBoxRight,
      ),
      ascent: Math.max(size * 0.9, m.actualBoundingBoxAscent),
      descent: Math.max(size * 0.3, m.actualBoundingBoxDescent),
    };
  }).map(convert);
}

// Partial geometry comes directly from the current audio position. There is
// no pen timer that can run ahead of a stalled, interrupted or replayed voice.
function frame(
  groups: ReturnType<typeof build>,
  index: number,
  progress: number,
) {
  const showing: Element[] = [];
  for (const [i, g] of groups.entries()) {
    if (i > index) break;
    if (i < index || progress >= 1) {
      showing.push(...g.elements);
      continue;
    }
    let pen = progress * g.length;
    for (const [j, s] of g.strokes.entries()) {
      if (pen <= 0) break;
      const path = visiblePath(s, pen);
      const el = g.elements[j];
      if (path === s.path) showing.push(el);
      else if (el.type === "line" || el.type === "arrow") {
        const version = 2 + Math.round(progress * 100000);
        showing.push({
          ...el,
          points: local(path),
          backgroundColor: "transparent",
          endArrowhead: null,
          version,
          versionNonce: version,
        });
      }
      pen -= s.length;
    }
    // Keep complete words together and bring each label in as its part appears.
    let pos = g.strokes.length;
    for (const [n, label] of g.text.entries()) {
      if (progress < (n + 0.5) / (g.text.length + 0.5)) break;
      if (label.leader) showing.push(g.elements[pos++]);
      showing.push(g.elements[pos++]);
    }
  }
  const layer = (e: Element) =>
    e.type === "text" ? 2 : e.backgroundColor === "transparent" ? 1 : 0;
  return showing.sort((a, b) => layer(a) - layer(b));
}

const initial = { appState: { viewBackgroundColor: "#ffffff" } };
export default function Surface({
  steps,
  index,
  progress,
  lang,
}: ComponentProps<typeof Board>) {
  const box = useRef<HTMLDivElement>(null);
  const [editor, set] = useState<ExcalidrawImperativeAPI>();
  const [api, ready] = useState<ExcalidrawImperativeAPI>();
  // The editor installs its empty initial scene asynchronously after calling
  // excalidrawAPI. Wait for that mount before painting even a single still.
  useLayoutEffect(() => {
    if (!editor) return;
    const first = requestAnimationFrame(() => ready(editor));
    return () => cancelAnimationFrame(first);
  }, [editor]);
  const [fonts, refresh] = useState(0);
  const groups = useMemo(() => build(steps), [steps, fonts]);
  useLayoutEffect(() => {
    if (!api || !box.current) return;
    const node = box.current;
    const fit = () => {
      const w = node.clientWidth,
        h = node.clientHeight;
      if (!w || !h) return;
      const value = Math.min(
        w / (width + 16),
        h / (height + 16),
      ) as NormalizedZoomValue;
      api.updateScene({
        appState: {
          zoom: { value },
          scrollX: (w / value - width) / 2,
          scrollY: (h / value - height) / 2,
        },
        captureUpdate: CaptureUpdateAction.NEVER,
      });
    };
    const onFonts = (e: FontFaceSetLoadEvent) => {
      if (e.fontfaces.some((f) => f.family.includes("Virgil")))
        refresh((n) => n + 1);
    };
    const observer = new ResizeObserver(fit);
    observer.observe(node);
    fit();
    document.fonts.addEventListener("loadingdone", onFonts);
    // Canvas measurement alone does not guarantee a load in all browsers.
    void document.fonts.load("32px Virgil").catch(() => {});
    return () => {
      observer.disconnect();
      document.fonts.removeEventListener("loadingdone", onFonts);
    };
  }, [api]);
  useLayoutEffect(() => {
    if (!api) return;
    const reduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    api.updateScene({
      elements: frame(
        groups,
        index,
        reduced ? 1 : Math.min(1, Math.max(0, progress || 0)),
      ),
      captureUpdate: CaptureUpdateAction.NEVER,
    });
  }, [api, groups, index, progress]);
  const description = steps
    .slice(0, index + 1)
    .map((s) =>
      [
        s.heading,
        s.say,
        ...s.draw.filter((d) => d.kind === "text").map((d) => d.text),
      ].join(" "),
    )
    .join(" ");
  return (
    <div
      className="chalk-live-board live-ink"
      role="img"
      lang={lang}
      aria-label={description || "Live whiteboard"}
      ref={box}
    >
      <div className="ink-viewport" inert>
        <Excalidraw
          excalidrawAPI={set}
          viewModeEnabled
          zenModeEnabled
          initialData={initial}
          handleKeyboardGlobally={false}
          autoFocus={false}
        />
      </div>
    </div>
  );
}
