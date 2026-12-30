import assert from "node:assert/strict";
import test from "node:test";
import {
  diagramCard,
  practiceCard,
  pathProgress,
  suggestedChapter,
  practiceOutcome,
  prioritize,
  sceneCard,
  teachOutcome,
  visualOutcome,
  weak,
} from "../src/studio/revision.ts";

test("path comparisons use completed pairs only and surface the outstanding gap", () => {
  const chapter = (title, before, after) => ({
    title,
    completed: false,
    diagnostic: { correct: before },
    practice: { correct: after },
  });
  assert.deepEqual(
    pathProgress([
      chapter("First", false, true),
      chapter("Second", true, undefined),
      chapter("Third", undefined, false),
      chapter("Fourth", true, true),
    ]),
    { next: "First", revisit: "Third", count: 2, initial: 1, practiced: 2 },
  );
});

test("path resumes at a missed concept and honors practice, completion and duplicate titles", () => {
  const start = { title: "Same", completed: false };
  const review = { ...start, diagnostic: { correct: false } };
  assert.equal(suggestedChapter([start, review]), 1);
  assert.equal(
    suggestedChapter([start, { ...review, practice: { correct: true } }]),
    0,
  );
  assert.equal(suggestedChapter([start, { ...review, completed: true }]), 0);
  assert.equal(suggestedChapter([{ ...review, completed: true }]), -1);
  assert.equal(suggestedChapter([]), -1);
});

test("only typed outcomes cross the network, never the response or narration", () => {
  const privateFields = {
    answer: "private",
    question: "private",
    audio: "private",
    evidence: "private",
    prompt: "private",
    choices: ["a", "b"],
  };
  const result = teachOutcome({
    ...privateFields,
    hasStrength: true,
    hasOmission: true,
    atMs: 1500,
  });
  assert.deepEqual(result, { kind: "teachback", atMs: 1500, result: "again" });
  assert.equal(
    teachOutcome({
      hasStrength: true,
      hasOmission: false,
      hasMisconception: false,
    }).result,
    "known",
  );
  assert.equal(
    teachOutcome({ hasStrength: true, hasMisconception: true }).result,
    "again",
  );
  assert.deepEqual(
    visualOutcome({
      ...privateFields,
      kind: "sequence",
      atMs: 2500,
      correct: true,
    }),
    { kind: "sequence", atMs: 2500, result: "known" },
  );
  const question = {
    ...privateFields,
    id: "c1",
    answer: 0,
    startMs: 0,
    explanation: "Check the picture.",
  };
  assert.deepEqual(practiceOutcome(question, 1), {
    kind: "practice",
    concept: "c1",
    atMs: 0,
    result: "again",
  });
  assert.deepEqual(practiceCard(question), {
    prompt: "private",
    answer: "a\nCheck the picture.",
  });
  assert.equal(
    practiceOutcome({ ...question, answer: null }, true).result,
    "known",
  );
});

test("the oldest due weak concepts come first, with future reviews in time order", () => {
  const row = (due, step, attempts = 1) => ({ due, step, attempts });
  const cards = [
    row(10, 1),
    row(44, 0),
    row(15, 0),
    row(13, 0),
    row(20, 0, 0),
    row(41, 1),
  ];
  assert.deepEqual(
    prioritize(cards, 20).map((c) => c.due),
    [13, 15, 10, 20, 41, 44],
  );
  assert.equal(weak(cards[4]), false);
  assert.equal(weak(cards[1]), true);
  assert.equal(cards[0].due, 10);
});

test("a recall gap hides only whole diagram labels in the original language", () => {
  const cue = {
    heading: "Sugar",
    history: ["Glucose moves in the blood."],
    phrase: "Insulin helps glucose enter cells.",
    regions: [
      { kind: "text", label: "Sugar" },
      { kind: "text", label: "glucose" },
    ],
  };
  assert.deepEqual(sceneCard(cue, "scene"), {
    prompt: "Which label fills the gap?\n_____ moves in the blood.",
    answer: "glucose\nGlucose moves in the blood.",
  });
  assert.equal(
    sceneCard(
      {
        ...cue,
        phrase: "कोशिका ऊर्जा बनाती है।",
        regions: [{ kind: "text", label: "ऊर्जा" }],
      },
      "scene",
    ).prompt.endsWith("कोशिका _____ बनाती है।"),
    true,
  );
  const noMatch = sceneCard(
    { ...cue, regions: [{ kind: "text", label: "lose" }] },
    "scene",
  );
  assert.equal(
    noMatch.answer,
    "Glucose moves in the blood. Insulin helps glucose enter cells.",
  );
  assert.equal(
    sceneCard(
      { ...cue, history: [], phrase: "", regions: [] },
      "doubt",
    ).answer.includes("no saved narration"),
    true,
  );
});

test("diagram cards keep the dealt order on the question side and map answers back to letters", () => {
  const a = { id: "a", label: "Root" };
  const b = { id: "b", label: "Stem" };
  const deal = { targets: [b, a], expected: [a, b] };
  const sequence = diagramCard({ ...deal, kind: "sequence" });
  assert.ok(sequence.prompt.indexOf("Stem") < sequence.prompt.indexOf("Root"));
  assert.equal(sequence.answer, "1. Root\n2. Stem");
  assert.equal(sequence.marks, undefined);
  const match = diagramCard({ ...deal, kind: "match" });
  assert.deepEqual(match.marks, deal.targets);
  assert.equal(match.answer, "A · Stem\nB · Root");
  const identify = diagramCard({ ...deal, kind: "identify", expected: [a] });
  assert.equal(identify.answer, "B · Root");
  assert.ok(!identify.prompt.includes("B ·"));
  const predict = diagramCard({
    ...deal,
    kind: "predict",
    lead: "A seed opens.",
    expected: [a],
  });
  assert.ok(predict.prompt.includes("A seed opens."));
  assert.equal(predict.answer, "Root");
});
