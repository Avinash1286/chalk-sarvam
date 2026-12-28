import type { Exchange } from "./turn";

export type Level = "beginner" | "intermediate" | "advanced";
export const prompts = {
  simplify: ["Simplify it", "Can you explain that more simply?"],
  example: ["Show an example", "Can you show me an example?"],
  why: ["Why?", "Why does that happen?"],
  what_if: [
    "Change one thing",
    "What if one condition changed? Compare the two outcomes.",
  ],
  check: [
    "Test me",
    "Ask me a question to check my understanding. Wait for my answer.",
  ],
} as const;
export type Intent = keyof typeof prompts | "ask" | "teach_back";
type Note = Exchange & { atMs: number };
export type LessonSession = {
  level: Level;
  language?: string;
  attempts?: number;
  microphoneLanguage?: string;
  notes: Note[];
};
export function newSession(): LessonSession {
  return { level: "intermediate", notes: [] };
}

// A player owns this short history. Never put private exchanges into web storage.
export function remember(session: LessonSession, note: Note) {
  session.notes.push(note);
  if (session.notes.length > 8) session.notes.splice(1, 1);
}
export function historyAt(
  session: LessonSession,
  atMs: number,
  interrupted: Exchange | null = null,
) {
  const visible: Exchange[] = session.notes
    .filter((n) => n.atMs <= atMs)
    .map(({ question, answer }) => ({ question, answer }));
  if (interrupted) visible.push(interrupted);
  const previous = visible.slice(-4);
  const older = visible.slice(0, -4);
  const memory = older.length > 4 ? [older[0], ...older.slice(-3)] : older;
  return { previous, memory };
}
