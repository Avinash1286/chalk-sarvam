import type { LessonSession } from "../lesson";
import type { Exchange } from "../turn";
import type { Frame, Plan, Step } from "./Canvas.jsx";

export type Drawing = {
  atMs: number;
  question: string;
  plan: Plan;
  frame: Frame;
  audio: (string | undefined)[];
  sources: string;
  notes: LessonSession["notes"];
  pending: Exchange | null;
};

export type Trail = { back: Drawing[]; forward: Drawing[] };

// Keep speech and ink together, in this tab only. Use the same window as the
// short conversation history so replay doesn't accumulate PCM indefinitely.
export function archive(back: Drawing[], page: Drawing | null) {
  return page ? [...back.slice(-7), page] : back;
}

export function turnPage(
  trail: Trail,
  direction: keyof Trail,
  current: Drawing | null,
) {
  const stack = trail[direction];
  const page = stack.at(-1);
  if (!page) return;
  const opposite = direction === "back" ? "forward" : "back";
  return {
    page,
    trail: {
      ...trail,
      [direction]: stack.slice(0, -1),
      [opposite]: archive(trail[opposite], current),
    },
  };
}

// A new video moment opens on the film. Rewinding also cuts off later ink
// and earlier branches, even if the learner then navigates back and forward.
export function atMoment(
  trail: Trail,
  current: Drawing | null,
  atMs: number,
): Trail {
  const seen = (page: Drawing) => page.atMs <= atMs;
  return {
    back: archive(
      trail.back.filter(seen),
      current && seen(current) ? current : null,
    ),
    forward: trail.forward.filter(seen),
  };
}

export function interrupted(question: string, completed: Step[]): Exchange {
  const spoken = completed
    .map((step) => step.say)
    .join(" ")
    .slice(0, 1650);
  return { question, answer: (spoken ? spoken + " " : "") + "[interrupted]" };
}

export function teachingStyle(question: string, heading: string) {
  if (/\b(simple|beginner|story|analogy|simplify|playful)\b/i.test(question))
    return "playful";
  return /\b(derive|derivation|prove|proof|equation|formula|calculate|technical|advanced|formal|precisely|in detail)\b/i.test(
    question + " " + heading,
  )
    ? "focused"
    : "playful";
}
