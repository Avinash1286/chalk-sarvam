export type Citation = { page: number; quote: string; box?: number[] };
export type SourceScene = {
  number: number;
  startMs: number;
  endMs: number;
  concepts: { id: string; title: string; evidence: Citation[] }[];
};
export type SourceMap = {
  document: string;
  title: string;
  scenes: SourceScene[];
};

export function currentScene(
  scenes: SourceScene[],
  seconds: number,
  ended: boolean,
) {
  if (!Number.isFinite(seconds) || seconds < 0) return;
  const ms = Math.floor(seconds * 1000 + 1e-6);
  const current = scenes.find((s) => s.startMs <= ms && ms < s.endMs);
  // The MP4 and segmented audio may carry a few samples of padding at the end.
  const final = scenes.at(-1);
  return current ?? (ended && final && ms >= final.endMs ? final : undefined);
}

export function published(scene: SourceScene, seconds: number) {
  return (
    scene.startMs >= 0 && scene.startMs < Math.floor(seconds * 1000 + 1e-6)
  );
}

export type Rect = [number, number, number, number];

export function validRect(box?: number[]): box is Rect {
  return (
    !!box &&
    box.length === 4 &&
    box.every((n) => Number.isFinite(n) && n >= 0 && n <= 1) &&
    box[0] < box[2] &&
    box[1] < box[3]
  );
}

// PDF extraction can split a single word into multiple glyph runs or
// insert a line break. Highlight the lines owning a unique matching span.
export function quoteLines(
  runs: { str: string; rect?: Rect }[],
  quote: string,
): Rect[] {
  const compact = (s: string) => s.normalize("NFKC").replace(/\s+/gu, "");
  const target = compact(quote);
  if (!target) return [];
  const parts = runs.map((run) => compact(run.str));
  const text = parts.join("");
  const match = text.indexOf(target);
  if (match === -1 || text.indexOf(target, match + 1) !== -1) return [];
  const found: Rect[] = [];
  let at = 0;
  for (let i = 0; i < parts.length && at < match + target.length; i++) {
    at += parts[i].length;
    if (parts[i] && at > match) {
      const { rect } = runs[i];
      if (!validRect(rect)) return [];
      found.push(rect);
    }
  }
  return found;
}
