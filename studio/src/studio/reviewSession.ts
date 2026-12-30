import type { Card, Grade } from "./revision";

export type Rating = { id: string; result: Grade; due: number };

// A session covers each card once, even if an early grade keeps it in the
// filter. When the next scheduled review arrives the card is eligible again.
export function reviewSession(
  cards: Card[],
  queue: Card[],
  ratings: Rating[],
  now: number,
  selection?: string,
) {
  const byId = new Map(cards.map((c) => [c.id, c]));
  const graded = ratings.filter(
    (r) => r.due > now && byId.get(r.id)?.due === r.due,
  );
  const seen = new Set(graded.map((g) => g.id));
  const left = queue.filter((c) => !seen.has(c.id));
  const index = Math.max(
    0,
    left.findIndex((c) => c.id === selection),
  );
  const done = graded.length;
  return {
    left,
    index,
    current: left[index],
    done,
    total: left.length + done,
    known: graded.filter((g) => g.result === "known").length,
  };
}

// Work from the order the learner saw before submitting. If they started
// in the middle, wrap to the first unreviewed card.
export function afterReview(left: Card[], id: string) {
  if (left.length < 2) return undefined;
  const i = left.findIndex((c) => c.id === id);
  return left[(i + 1) % left.length].id;
}
