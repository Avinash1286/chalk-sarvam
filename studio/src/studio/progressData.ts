import { request, readCue } from "./api";
import type { LearningPath } from "./Paths";
import type { Exercise } from "./studyPractice";
import { deal, visualExercises } from "./live/visual";
import { diagramCard, sceneCard, practiceCard, type Card } from "./revision";

export async function loadProgress(signal: AbortSignal) {
  let now = Date.now();
  async function all<T extends { id: string }>(path: string) {
    const unique = new Map<string, T>();
    let cursor: string | null = null;
    do {
      const page: { items: T[]; cursor: string | null; now?: number } =
        await request(
          path + (cursor ? "?cursor=" + encodeURIComponent(cursor) : ""),
        );
      signal.throwIfAborted();
      for (const row of page.items) unique.set(row.id, row);
      if (page.now !== undefined) now = page.now;
      cursor = page.cursor;
    } while (cursor);
    return [...unique.values()];
  }
  const [cards, paths] = await Promise.all([
    all<Card>("revision"),
    all<LearningPath>("paths"),
  ]);
  return {
    cards,
    paths: paths.filter((p) => p.status === "ready"),
    offset: now - Date.now(),
  };
}

export async function resolveCard(
  card: Card,
  signal: AbortSignal,
  hasFrame: boolean,
) {
  if (card.kind === "practice") {
    const { items } = await request<{ items: Exercise[] }>(
      "jobs/" + encodeURIComponent(card.job) + "/practice",
    );
    const source = items.find((item) => item.id === card.ref);
    if (!source) throw new Error("Missing source");
    return practiceCard(source);
  }
  let cue = await readCue(card.job, card.atMs, signal);
  if (card.kind === "teachback" && cue.endMs - 1 > card.atMs) {
    // Teach-back evidence points to the first word. Read through that line.
    cue = await readCue(card.job, cue.endMs - 1, signal);
  }
  const task = visualExercises(cue).find((t) => t.kind === card.kind);
  if (task) {
    const question = diagramCard(deal([task])[0]);
    if (hasFrame || !question.marks) return question;
  }
  return sceneCard(cue, card.kind);
}
