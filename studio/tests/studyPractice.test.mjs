import assert from "node:assert/strict";
import test from "node:test";
import {
  startRound,
  answerQuestion,
  advance,
  replayRange,
  chapters,
  chooseChapter,
  translatedExercise,
} from "../src/studio/studyPractice.ts";

const one = {
  id: "c1",
  choices: ["Yes", "No"],
  answer: 0,
  scene: 1,
  startMs: 0,
};
const two = { id: "c2", choices: [], answer: null, scene: 2, startMs: 10040 };

test("practice language changes preserve picks, grading, page and replay", () => {
  const original = {
    ...one,
    page: 2,
    question: "Warm?",
    explanation: "Heat enters.",
  };
  const round = answerQuestion(startRound([original]), 1);
  const translated = translatedExercise(original, {
    question: "गरम?",
    choices: ["हाँ", "नहीं"],
    explanation: "ऊष्मा आती है।",
    // No translated fields can redirect the replay or change the grade.
    answer: 1,
    page: 9,
    scene: 2,
    startMs: 9999,
  });
  assert.equal(translated.choices[round.picked], "नहीं");
  assert.equal(translated.answer, 0);
  assert.equal(translated.page, 2);
  assert.equal(translated.scene, 1);
  assert.equal(translated.startMs, 0);
  assert.equal(translatedExercise(original), original);
  assert.equal(translatedExercise(original, { choices: [] }), original);
  assert.deepEqual(round.missed, [original]);
  assert.equal(original.question, "Warm?");
});

test("grade a multiple-choice item only once and retry just missed concepts", () => {
  let round = startRound([one, two]);
  assert.equal(advance(round), round);
  for (const invalid of [true, null, 1.5, 2, -1])
    assert.equal(answerQuestion(round, invalid), round);
  round = answerQuestion(round, 1);
  assert.equal(answerQuestion(round, 0), round);
  assert.deepEqual(round.missed, [one]);
  round = advance(round);
  assert.equal(round.index, 1);
  assert.equal(round.revealed, false);
  assert.equal(answerQuestion(round, true), round);
  round = answerQuestion({ ...round, revealed: true }, true);
  assert.deepEqual(round.missed, [one]);
  const retry = startRound(round.missed);
  assert.deepEqual(retry.items, [one]);
  assert.deepEqual(answerQuestion(retry, 0).missed, []);
});
test("a flashcard needs a self-rating before advancing", () => {
  let round = { ...startRound([two]), revealed: true };
  assert.equal(advance(round), round);
  assert.equal(answerQuestion(round, 0), round);
  round = answerQuestion(round, false);
  assert.deepEqual(round.missed, [two]);
  assert.equal(advance(round).index, 1);
});
test("single-player clips use actual scene ends rounded to the first 25 fps cut", () => {
  const job = { sceneEnds: [10.026, 20], published_seconds: 20 };
  assert.deepEqual(replayRange(one, job), { start: 0, end: 10.04 });
  assert.deepEqual(replayRange(two, job), { start: 10.04, end: 20 });
  assert.equal(replayRange(two, { ...job, published_seconds: 11 }), undefined);
  assert.equal(replayRange({ ...two, scene: 3 }, job), undefined);
  assert.equal(replayRange({ ...two, startMs: 20000 }, job), undefined);
});

const notes = {
  id: "doc",
  concepts: Array.from({ length: 5 }, (_, i) => ({
    title: "Concept " + (i + 1),
    id: "c" + (i + 1),
  })),
  selection: { mode: "overview", first: 2, last: 3, concepts: [] },
};
test("chapter links need complete lessons citing every concept in the same document", () => {
  const lesson = {
    status: "ready",
    id: "ok",
    study: { document: "doc" },
    sourceIds: [["c1"], ["c2"]],
  };
  const invalid = { ...lesson, id: "bad", sourceIds: [["c3", "c4", "c5"]] };
  const parts = chapters(notes, [
    { ...invalid, status: "failed" },
    { ...invalid, status: "generating" },
    { ...invalid, study: { document: "different" } },
    { ...invalid, sourceIds: [["c3"]] },
    lesson,
  ]);
  assert.deepEqual(
    parts.map((p) => p.ids),
    [["c1", "c2"], ["c3", "c4"], ["c5"]],
  );
  assert.deepEqual(
    parts.map((p) => p.lesson),
    ["ok", undefined, undefined],
  );
  assert.deepEqual(chooseChapter(notes, parts[1]).selection, {
    mode: "deep",
    document: "doc",
    concepts: ["c3", "c4"],
  });
  assert.equal(
    chooseChapter({ ...notes, selection: { mode: "revision" } }, parts[1])
      .selection.mode,
    "revision",
  );
  assert.equal(notes.selection.first, 2);
});
