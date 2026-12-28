import type { VideoJob } from "./api";
import type { StudyNotes } from "./study";

export type Exercise = {
  id: string;
  question: string;
  choices: string[];
  answer: number | null;
  explanation: string;
  page: number;
  scene: number;
  startMs: number;
};
export type Translation = Pick<
  Exercise,
  "question" | "choices" | "explanation"
> & {
  terms: { original: string; translated: string }[];
};

// Switching languages changes only the display. The canonical exercise and
// round own the correct choice, all attempts, the page and the replay cue.
export function translatedExercise(item: Exercise, translation?: Translation) {
  if (!translation || item.choices.length !== translation.choices.length)
    return item;
  const { question, choices, explanation } = translation;
  return { ...item, question, choices, explanation };
}

export type Round = {
  items: Exercise[];
  index: number;
  picked?: number | boolean;
  revealed: boolean;
  missed: Exercise[];
};

export function startRound(items: Exercise[]): Round {
  return { items, index: 0, revealed: false, missed: [] };
}

export function answerQuestion(round: Round, pick: number | boolean): Round {
  const item = round.items[round.index];
  if (!item || round.picked !== undefined) return round;
  let correct;
  if (item.answer === null) {
    if (!round.revealed || typeof pick !== "boolean") return round;
    correct = pick;
  } else {
    if (
      typeof pick !== "number" ||
      !Number.isInteger(pick) ||
      pick < 0 ||
      pick >= item.choices.length
    )
      return round;
    correct = pick === item.answer;
  }
  return {
    ...round,
    picked: pick,
    revealed: true,
    missed: correct ? round.missed : [...round.missed, item],
  };
}

export function advance(round: Round): Round {
  if (round.picked === undefined) return round;
  return {
    ...round,
    index: round.index + 1,
    picked: undefined,
    revealed: false,
  };
}

export function replayRange(
  item: Exercise,
  job: Pick<VideoJob, "sceneEnds" | "published_seconds">,
) {
  const end = job.sceneEnds[item.scene - 1];
  const start = item.startMs / 1000;
  if (
    !Number.isFinite(end) ||
    !Number.isFinite(start) ||
    start < 0 ||
    start >= end ||
    end > job.published_seconds + 0.05
  )
    return;
  return {
    start,
    end: Math.min(Math.ceil(end * 25 - 1e-8) / 25, job.published_seconds),
  };
}

type Chapter = {
  number: number;
  title: string;
  ids: string[];
  lesson?: string;
};

// Small note sets can have a single idea per chapter. Longer sets group
// consecutive ideas while keeping prerequisite order from the source analysis.
export function chapters(
  notes: StudyNotes,
  jobs: Pick<VideoJob, "study" | "sourceIds" | "status" | "id">[],
): Chapter[] {
  const size = Math.max(1, Math.min(3, Math.ceil(notes.concepts.length / 3)));
  const available = jobs
    .filter(
      (j) =>
        j.study?.document === notes.id &&
        j.status === "ready" &&
        j.sourceIds?.length,
    )
    .map((j) => ({ id: j.id, cited: new Set(j.sourceIds!.flat()) }));
  const parts: Chapter[] = [];
  for (let i = 0; i < notes.concepts.length; i += size) {
    const group = notes.concepts.slice(i, i + size);
    const ids = group.map((c) => c.id);
    const match = available.find((j) => ids.every((id) => j.cited.has(id)));
    parts.push({
      number: parts.length + 1,
      title: group.map((c) => c.title).join(" · "),
      ids,
      lesson: match?.id,
    });
  }
  return parts;
}

export function chooseChapter(notes: StudyNotes, chapter: Chapter): StudyNotes {
  return {
    ...notes,
    selection: {
      document: notes.id,
      mode: notes.selection.mode === "revision" ? "revision" : "deep",
      concepts: chapter.ids,
    },
  };
}
