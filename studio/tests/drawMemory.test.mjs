import test from "node:test";
import assert from "node:assert/strict";
import {
  archive,
  atMoment,
  interrupted,
  teachingStyle,
  turnPage,
} from "../src/studio/live/draw/boardMemory.ts";
import { historyAt } from "../src/studio/live/lesson.ts";

function drawing(question, atMs = 5000) {
  return {
    question,
    atMs,
    plan: { turnId: question, still: { elements: [{ id: question }] } },
    frame: { index: 1, f: 0.42 },
    audio: ["first", "second"],
    notes: [],
    pending: interrupted(question, [{ say: "First phrase." }]),
  };
}

test("back restores exact visible ink, replay audio and only the completed phrases", () => {
  const a = drawing("A");
  const b = drawing("B");
  const back = turnPage({ back: [a], forward: [] }, "back", b);
  assert.equal(back.page.plan.still, a.plan.still);
  assert.equal(back.page.frame.f, 0.42);
  assert.deepEqual(back.page.audio, ["first", "second"]);
  const { previous } = historyAt(back.page, 5000, back.page.pending);
  assert.deepEqual(previous, [
    { question: "A", answer: "First phrase. [interrupted]" },
  ]);
  assert.equal(interrupted("A", []).answer, "[interrupted]");
  assert.equal(turnPage(back.trail, "back", back.page), undefined);
  const again = turnPage(back.trail, "forward", back.page);
  assert.equal(again.page, b);
  assert.deepEqual(again.trail, { back: [a], forward: [] });
});

test("the paused frame retains earlier boards and a rewind excludes later ink in both directions", () => {
  const first = drawing("A", 3000);
  const now = drawing("B", 5000);
  const later = drawing("C", 8000);
  const lesson = atMoment({ back: [first], forward: [later] }, now, 5000);
  assert.deepEqual(lesson, { back: [first, now], forward: [] });
  const restored = turnPage(lesson, "back", null);
  assert.equal(restored.page, now);
  assert.deepEqual(restored.trail, { back: [first], forward: [] });
  const rewind = atMoment(restored.trail, restored.page, 4000);
  assert.deepEqual(rewind, { back: [first], forward: [] });
  assert.deepEqual(atMoment(rewind, null, 2999), { back: [], forward: [] });
});

test("the replay window releases old speech and snapshots", () => {
  const drawings = Array.from({ length: 12 }, (_, i) => drawing(String(i)));
  assert.deepEqual(drawings.reduce(archive, []), drawings.slice(-8));
});

test("presentation follows the question without a level or style dropdown", () => {
  assert.equal(teachingStyle("Why does this move?", "A moving car"), "playful");
  assert.equal(teachingStyle("Derive this", "Speed"), "focused");
  assert.equal(teachingStyle("What is this?", "Quadratic formula"), "focused");
  assert.equal(
    teachingStyle("Use a simple analogy", "Quadratic formula"),
    "playful",
  );
});
