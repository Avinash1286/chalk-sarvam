import type { Exchange } from "./turn";

export type Intent = "ask" | "teach_back";
type Note = Exchange & { atMs: number };
export type LessonSession = {
  attempts?: number;
  notes: Note[];
};
export function newSession(): LessonSession {
  return { notes: [] };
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
  if (interrupted)
    visible.push({
      question: interrupted.question,
      answer: interrupted.answer,
    });
  const previous = visible.slice(-4);
  const older = visible.slice(0, -4);
  const memory = older.length > 4 ? [older[0], ...older.slice(-3)] : older;
  return { previous, memory };
}
