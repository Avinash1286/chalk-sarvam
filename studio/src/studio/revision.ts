import type { TeachBackResult } from "./live/teachBack";
import type { VisualAttempt, VisualExercise } from "./live/visual";
import type { Cue } from "./live/moment";
import type { Exercise } from "./studyPractice";

export type Grade = "again" | "known";
export type Activity =
  | { kind: "doubt"; atMs: number }
  | { kind: "scene" }
  | { kind: "practice"; concept: string; atMs: number; result: Grade }
  | { kind: "teachback" | VisualAttempt["kind"]; atMs: number; result: Grade };

export type Card = {
  id: string;
  job: string;
  kind: Activity["kind"];
  ref: string;
  scene: number;
  atMs: number;
  attempts: number;
  known: number;
  step: number;
  due: number;
  updatedAt: number;
  recent: { time: number; grade: Grade; review: boolean }[];
};

export const activityNames = {
  practice: "From your notes",
  teachback: "Teach back",
  doubt: "Saved doubt",
  scene: "Lesson recall",
  identify: "Find the drawing",
  match: "Match the labels",
  sequence: "Sequence",
  predict: "Predict the next step",
} satisfies Record<Activity["kind"], string>;

// Project only learning signals. Never serialize free text, audio or a learner's choice.
export function visualOutcome({
  kind,
  atMs,
  correct,
}: VisualAttempt): Activity {
  return { kind, atMs, result: correct ? "known" : "again" };
}

export function teachOutcome({
  hasStrength,
  hasOmission,
  hasMisconception,
  atMs,
}: TeachBackResult): Activity {
  return {
    kind: "teachback",
    atMs,
    result:
      hasStrength && !hasOmission && !hasMisconception ? "known" : "again",
  };
}

export function practiceOutcome(
  item: Exercise,
  pick: number | boolean,
): Activity {
  const correct = item.answer === null ? pick === true : item.answer === pick;
  return {
    kind: "practice",
    concept: item.id,
    atMs: item.startMs,
    result: correct ? "known" : "again",
  };
}

export const weak = (card: Card) => card.attempts > 0 && card.step === 0;

// Compare the same chapters only. A skipped check has no outcome.
type ChapterResult = {
  title: string;
  completed: boolean;
  diagnostic?: { correct?: boolean };
  practice?: { correct?: boolean };
};
export const needsReview = (c: ChapterResult) =>
  !c.completed && (c.practice?.correct ?? c.diagnostic?.correct) === false;

// Return an index, since two chapters can have the same learner-facing title.
export function suggestedChapter(chapters: ChapterResult[]) {
  const review = chapters.findIndex(needsReview);
  return review < 0 ? chapters.findIndex((c) => !c.completed) : review;
}

export function pathProgress(chapters: ChapterResult[]) {
  const paired = chapters.filter(
    (c) =>
      c.diagnostic?.correct !== undefined && c.practice?.correct !== undefined,
  );
  return {
    next: chapters.find((c) => !c.completed)?.title,
    revisit: chapters.find(needsReview)?.title,
    count: paired.length,
    initial: paired.filter((c) => c.diagnostic?.correct).length,
    practiced: paired.filter((c) => c.practice?.correct).length,
  };
}

export function prioritize(cards: Card[], now: number) {
  return [...cards].sort(
    (a, b) =>
      Number(b.due <= now) - Number(a.due <= now) ||
      (a.due <= now ? Number(weak(b)) - Number(weak(a)) : 0) ||
      a.due - b.due ||
      a.scene - b.scene,
  );
}

export function practiceCard(item: Exercise) {
  const answer = item.answer === null ? "" : item.choices[item.answer];
  return {
    prompt: item.question,
    answer: [answer, item.explanation].filter(Boolean).join("\n"),
  };
}

// The deal is shuffled once per card. Only the answer uses the teaching order.
export function diagramCard(task: VisualExercise) {
  const choices = task.targets.map((r) => r.label).join("\n• ");
  const letter = (id: string) =>
    "ABCD"[task.targets.findIndex((r) => r.id === id)];
  const [target] = task.expected;
  switch (task.kind) {
    case "sequence":
      return {
        prompt: "Recall the order of these steps.\n• " + choices,
        answer: task.expected.map((r, i) => i + 1 + ". " + r.label).join("\n"),
      };
    case "predict":
      return {
        prompt:
          "Which line followed this one?\n“" + task.lead + "”\n• " + choices,
        answer: target.label,
      };
    case "identify":
      return {
        prompt: "Which drawing went with this line?\n“" + target.label + "”",
        answer: letter(target.id) + " · " + target.label,
        marks: task.targets,
      };
    case "match":
      return {
        prompt:
          "Where does each label belong?\n• " +
          task.expected.map((r) => r.label).join("\n• "),
        answer: task.targets
          .map((r) => letter(r.id) + " · " + r.label)
          .join("\n"),
        marks: task.targets,
      };
  }
}

// Reuse words already spoken in this scene. If a diagram label occurs in the
// explanation, hide it for recall. Never fabricate an answer for older imports.
export function sceneCard(cue: Cue, kind: Card["kind"]) {
  const lines = [...cue.history, cue.phrase]
    .map((s) => s.trim())
    .filter(Boolean);
  if (kind === "scene") {
    const labels = cue.regions
      .filter((r) => r.kind === "text" && r.label !== cue.heading)
      .map((r) => r.label.trim())
      .filter((s) => s.length > 1)
      .sort((a, b) => b.length - a.length);
    for (const label of labels) {
      const quoted = label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      const pattern = new RegExp(
        "(?<![\\p{L}\\p{M}\\p{N}])" + quoted + "(?![\\p{L}\\p{M}\\p{N}])",
        "giu",
      );
      const line = lines.find(
        (l) => l.length > label.length + 6 && l.match(pattern),
      );
      if (line)
        return {
          prompt:
            "Which label fills the gap?\n" + line.replace(pattern, "_____"),
          answer: label + "\n" + line,
        };
    }
  }
  const title = cue.heading || cue.title;
  const prompt =
    kind === "doubt"
      ? "What was happening at your saved moment?"
      : "Explain this idea in your own words.";
  return {
    prompt: title ? title + "\n" + prompt : prompt,
    answer:
      (kind === "scene" ? lines : lines.slice(-2)).join(" ") ||
      "This moment has no saved narration. Revisit the drawing to check your explanation.",
  };
}
