import assert from "node:assert/strict";
import test from "node:test";
import { afterReview, reviewSession } from "../src/studio/reviewSession.ts";

const a = { id: "a", due: 5 };
const b = { id: "b", due: 7 };
const c = { id: "c", due: 9 };
const deck = [a, b, c];

test("the selected card stays put when another review becomes due", () => {
  const result = reviewSession(deck, [c, a, b], [], 10, "b");
  assert.equal(result.current, b);
  assert.equal(result.index, 2);
  assert.equal(afterReview(result.left, "b"), "c");
  assert.equal(afterReview([b], "b"), undefined);
});
test("early practice moves on even when the server leaves the due date unchanged", () => {
  const session = reviewSession(
    deck,
    deck,
    [{ id: "b", result: "known", due: 7 }],
    3,
    afterReview(deck, "b"),
  );
  assert.deepEqual(session.left, [a, c]);
  assert.equal(session.current, c);
  assert.equal(session.done, 1);
  assert.equal(session.total, 3);
  assert.equal(session.known, 1);
});
test("a completed review returns on schedule and a removed card is forgotten", () => {
  const grades = [
    { id: "a", result: "again", due: 5 },
    { id: "b", result: "known", due: 7 },
  ];
  const complete = reviewSession(deck, [], grades, 4);
  assert.equal(complete.done, 2);
  assert.equal(complete.known, 1);
  assert.equal(complete.current, undefined);
  const due = reviewSession([a, c], [a], grades, 5);
  assert.equal(due.current, a);
  assert.equal(due.total, 1);
  assert.equal(due.done, 0);
});
test("a changed schedule from another tab invalidates a stale review", () => {
  const graded = [{ id: "a", result: "known", due: 88 }];
  assert.equal(reviewSession(deck, deck, graded, 0).current, a);
});
