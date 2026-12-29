import type { Cue, Region } from "../moment";

// Work entirely from what was on the screen when the learner paused. The
// cue service already applies this cutoff. Keep the same boundary for replays.
export function visiblePracticeCue(cue: Cue): Cue {
  return {
    ...cue,
    regions: cue.regions.filter(
      ({ atMs, box: [l, t, r, b] }) =>
        (atMs === undefined || atMs <= cue.atMs) &&
        l >= 0 &&
        t >= 0 &&
        r <= 1 &&
        b <= 1 &&
        r > l &&
        b > t,
    ),
  };
}

const pixels =
  /\b(?:pixels?|pixelated|pixelation|edge detection|image edges|image contrast)\b|पिक्से?ल|পিক্সেল|பிக்சல்|పిక్సెల్|પિક્સેલ|ಪಿಕ್ಸೆಲ್|പിക്സൽ|ਪਿਕਸਲ|ପିକ୍ସେଲ/iu;

export function pixelSources(cue: Cue): Region[] {
  if (!pixels.test([cue.heading, cue.phrase, ...cue.history].join(" ")))
    return [];
  const heading = cue.regions.find(
    (r) => r.kind === "text" && r.label === cue.heading,
  );
  const drawings: Region[] = [];
  for (const part of cue.regions) {
    if (part.kind !== "graphic") continue;
    const [l, t, r, b] = part.box;
    // Painted ownership boxes can contain blank margins extending right up
    // to the heading. Exclude lettering from the patch on a drawing.
    const top =
      heading && heading.box[1] <= t && heading.box[3] < b
        ? Math.max(t, heading.box[3])
        : t;
    if (r - l >= 0.08 && b - top >= 0.12)
      drawings.push({ ...part, box: [l, top, r, b] });
  }
  const area = ({ box: [l, t, r, b] }: Region) => (r - l) * (b - t);
  return drawings.sort((a, b) => area(b) - area(a));
}

export const GRID = 8;
export const SAMPLE = GRID * 4;
export type EdgeSample = {
  x: number;
  y: number;
  colors: string[];
  correct: Set<number>;
};

// Search a thumbnail of the real held frame for a clear edge among areas of
// lower contrast. Use adjacent luminance differences on the displayed grid,
// never a pre-picked answer coordinate or an inferred object classification.
export function findEdge(
  rgb: Uint8ClampedArray,
  marginX = 0,
  marginY = 0,
): EdgeSample | undefined {
  if (rgb.length !== SAMPLE * SAMPLE * 4) return;
  const light = Array.from(
    { length: SAMPLE * SAMPLE },
    (_, i) =>
      rgb[i * 4] * 0.299 + rgb[i * 4 + 1] * 0.587 + rgb[i * 4 + 2] * 0.114,
  );
  let best: EdgeSample | undefined;
  let bestScore = 0;
  // The canvas uses white padding to preserve aspect ratio. Never turn
  // that artificial boundary into a quiz answer.
  for (let y = marginY; y <= SAMPLE - GRID - marginY; y++) {
    for (let x = SAMPLE - GRID - marginX; x >= marginX; x--) {
      const correct = new Set<number>();
      let strength = 0;
      for (let v = 0; v < GRID; v++) {
        for (let u = 0; u < GRID; u++) {
          const i = (y + v) * SAMPLE + x + u;
          const p = v * GRID + u;
          for (const d of [1, SAMPLE]) {
            if ((d === 1 ? u : v) === GRID - 1) continue;
            const contrast = Math.abs(light[i] - light[i + d]);
            if (contrast < 52) continue;
            correct.add(p);
            correct.add(p + (d === 1 ? 1 : GRID));
            strength += contrast;
          }
        }
      }
      if (correct.size < 5 || correct.size > 40) continue;
      // Prefer a single clear stroke over a dense cluster of lines.
      const score = strength / (1 + Math.abs(correct.size - 20) / 8);
      if (score <= bestScore) continue;
      bestScore = score;
      const colors = Array.from({ length: GRID * GRID }, (_, i) => {
        const k = 4 * ((y + Math.floor(i / GRID)) * SAMPLE + x + (i % GRID));
        return "rgb(" + rgb[k] + ", " + rgb[k + 1] + ", " + rgb[k + 2] + ")";
      });
      best = { x: x / SAMPLE, y: y / SAMPLE, colors, correct };
    }
  }
  return best;
}

export function coordinate(text: string) {
  const answer = text
    .toLowerCase()
    .trim()
    .replace(/[.!?।]+$/u, "")
    .replace(/\b(one|two|three|four|five|six|seven|eight)\b/g, (n) =>
      String(
        "one two three four five six seven eight".split(" ").indexOf(n) + 1,
      ),
    );
  const match = /^(?:square |cell )?([a-h])\s*([1-8])$/.exec(answer);
  if (match) return (Number(match[2]) - 1) * GRID + match[1].charCodeAt(0) - 97;
  const byRow = /^(?:row\s+)?([1-8])[, ]+(?:column\s+)?([1-8])$/.exec(answer);
  if (byRow) return (Number(byRow[1]) - 1) * GRID + Number(byRow[2]) - 1;
}
