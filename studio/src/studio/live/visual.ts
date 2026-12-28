import type { Cue, Region } from "./moment";

export type VisualExercise = {
  kind: "identify" | "sequence" | "match" | "predict";
  targets: Region[];
  expected: Region[];
  lead?: string;
};

export type VisualAttempt = {
  kind: VisualExercise["kind"];
  scene: number;
  atMs: number;
  correct: boolean;
  regionIds: string[];
  prompt: string;
  answer: string;
};

const key = (value: string) =>
  value.normalize().trim().toLowerCase().replace(/\s+/gu, " ");

function area({ box: [l, t, r, b] }: Region) {
  return (r - l) * (b - t);
}

function overlaps(
  { box: [l, t, r, b] }: Region,
  { box: [x, y, u, v] }: Region,
) {
  return l < u && x < r && t < v && y < b;
}

// A trace can have many disconnected pieces. Prefer its largest clear target,
// never require choosing between two fragments of the same spoken line.
function distinct(regions: Region[]) {
  const sorted = regions.sort((a, b) => area(b) - area(a));
  const select = (items: Region[]) => {
    const kept: Region[] = [];
    for (const item of items) {
      if (
        !kept.some(
          (r) =>
            r.id === item.id ||
            key(r.label) === key(item.label) ||
            overlaps(r, item),
        )
      )
        kept.push(item);
      if (kept.length === 4) break;
    }
    return kept;
  };
  const primary = select(sorted);
  // An enclosing outline may cover all the otherwise independent drawings.
  if (primary.length < 2 && sorted.length > 2) return select(sorted.reverse());
  return primary;
}

// All evidence comes from the owner's visible context at this pause. We do
// not fetch later frames or assume that a nearby arrow belongs to a noun.
export function visualExercises(cue: Cue): VisualExercise[] {
  // The current line can still be a single word of a longer sentence.
  const lines = [...cue.history, cue.phrase].map(key);
  const complete = cue.history.length + Number(cue.endMs <= cue.atMs);
  const index = (r: Region) => lines.indexOf(key(r.label));
  const visible = cue.regions.filter(
    ({ label, box: [l, t, r, b] }) =>
      key(label) &&
      l >= 0 &&
      t >= 0 &&
      r <= 1 &&
      b <= 1 &&
      r - l >= 0.025 &&
      b - t >= 0.025,
  );
  const drawings = distinct(
    visible.filter(
      (r) =>
        r.kind === "graphic" &&
        index(r) >= 0 &&
        index(r) < complete &&
        index(r) === lines.lastIndexOf(key(r.label)),
    ),
  ).sort((a, b) => index(a) - index(b));
  const text = visible.filter(
    (r) => r.kind === "text" && key(r.label) !== key(cue.heading),
  );
  const labels = distinct(
    text.filter(
      (r) =>
        !text.some((other) => other !== r && key(other.label) === key(r.label)),
    ),
  );

  const tasks: VisualExercise[] = [];
  if (drawings.length >= 2) {
    const target = drawings.at(-1)!;
    tasks.push({ kind: "identify", targets: drawings, expected: [target] });
    tasks.push({ kind: "sequence", targets: drawings, expected: drawings });
  }
  // Cover precisely the recorded label boxes, preserving their diagrams.
  if (labels.length >= 2)
    tasks.push({ kind: "match", targets: labels, expected: labels });
  // Only ask "next" when we know the exact preceding phrase. Never bridge a
  // missing cue, and never count a repeated prompt as a unique lead-in.
  for (const answer of drawings.slice().reverse()) {
    const prior = index(answer) - 1;
    if (
      prior < 0 ||
      !lines[prior] ||
      lines.indexOf(lines[prior]) !== lines.lastIndexOf(lines[prior])
    )
      continue;
    const alternatives = drawings.filter((r) => index(r) !== prior);
    if (alternatives.length >= 2) {
      // Predict before the other rounds show the original labels and order.
      tasks.unshift({
        kind: "predict",
        targets: alternatives,
        expected: [answer],
        lead: cue.history[prior],
      });
      break;
    }
  }
  return tasks;
}

function shuffle(items: Region[]) {
  const values = items.slice();
  for (let i = values.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [values[i], values[j]] = [values[j], values[i]];
  }
  return values;
}

// Randomize on launch, never on render or after an answer. The letter printed
// next to a drawing must not disclose the sequence or the label order.
export function deal(exercises: VisualExercise[]): VisualExercise[] {
  return exercises.map((task) => ({
    ...task,
    targets: shuffle(task.targets),
    expected: task.kind === "match" ? shuffle(task.expected) : task.expected,
  }));
}

export function checkVisual(task: VisualExercise, picks: string[]) {
  if (
    picks.length !== task.expected.length ||
    new Set(picks).size !== picks.length ||
    !picks.every((id) => task.targets.some((r) => r.id === id))
  )
    return;
  return task.expected.map((target, i) => target.id === picks[i]);
}

export function visualPrompt(task: VisualExercise) {
  switch (task.kind) {
    case "identify":
      return "Which drawing went with this line?";
    case "sequence":
      return "Select the drawings in the order they were explained.";
    case "match":
      return "Put each label back on the diagram.";
    case "predict":
      return "Which line came immediately after this one?";
  }
}

export function visualAttempt(
  cue: Cue,
  task: VisualExercise,
  checks: boolean[],
  describe: (r: Region) => string,
): VisualAttempt {
  const { kind, expected, lead } = task;
  const prompt = visualPrompt(task);
  const clue = kind === "identify" ? expected[0].label : lead;
  const where = (r: Region) => {
    const description = describe(r);
    if (
      !task.targets.some(
        (other) => other !== r && describe(other) === description,
      )
    )
      return description;
    const [l, t, u, b] = r.box;
    return (
      description +
      " (" +
      Math.round((l + u) * 50) +
      "% across, " +
      Math.round((t + b) * 50) +
      "% down)"
    );
  };
  const answer = expected
    .map((r, i) => {
      if (kind === "match") return r.label + " — " + where(r);
      if (kind === "identify") return where(r);
      if (kind === "sequence") return i + 1 + ". " + r.label;
      return r.label;
    })
    .join("\n");
  return {
    kind,
    scene: cue.scene,
    atMs: cue.atMs,
    correct: checks.every(Boolean),
    regionIds: expected.map((r) => r.id),
    prompt: clue
      ? prompt + " “" + clue + "”"
      : prompt + " " + task.targets.map((r) => r.label).join(" · "),
    answer,
  };
}
