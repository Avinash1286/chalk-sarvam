import assert from "node:assert/strict";
import test from "node:test";
import {
  currentScene,
  published,
  quoteLines,
  validRect,
} from "../src/studio/sources.ts";

const scenes = [
  { number: 1, startMs: 0, endMs: 12880 },
  { number: 2, startMs: 12880, endMs: 30000 },
];
test("sources use the first frame of a new scene, including an end with AAC padding", () => {
  assert.equal(currentScene(scenes, 0, false), scenes[0]);
  assert.equal(currentScene(scenes, 12.8799, false), scenes[0]);
  assert.equal(currentScene(scenes, 12.88, false), scenes[1]);
  assert.equal(currentScene(scenes, 30.001, true), scenes[1]);
  assert.equal(currentScene([], 30, true), undefined);
  assert.equal(currentScene(scenes, 30.001, false), undefined);
  assert.equal(currentScene([scenes[1]], 3, false), undefined);
});
test("time links start only when a new scene has published frames", () => {
  assert.equal(published(scenes[0], 0), false);
  assert.equal(published(scenes[0], 0.04), true);
  assert.equal(published(scenes[1], 12.88), false);
  assert.equal(published(scenes[1], 12.92), true);
});
test("mark digital source lines even when words break across glyph runs", () => {
  const rect = [0.1, 0.15, 0.6, 0.25],
    next = [0.1, 0.25, 0.7, 0.35];
  const runs = [
    { str: "Header" },
    { str: "An efﬁcient", rect },
    { str: " " },
    { str: " pendulum", rect: next },
  ];
  assert.deepEqual(quoteLines(runs, "An efficient\npendulum"), [rect, next]);
  assert.deepEqual(quoteLines(runs, "pendulum"), [next]);
  assert.deepEqual(quoteLines([...runs, ...runs], "pendulum"), []);
  assert.deepEqual(quoteLines(runs, "header"), []);
  assert.deepEqual(quoteLines(runs, "Header"), []);
  assert.deepEqual(quoteLines(runs, " "), []);
});
test("OCR overlays reject broken coordinates", () => {
  assert.ok(validRect([0, 0, 1, 1]));
  for (const box of [
    [0.4, 0, 0.3, 0.5],
    [0, 0, 0.2, 0],
    [0, 0, 1.01, 1],
    [0, 0, 1, NaN],
    undefined,
    [],
  ])
    assert.equal(validRect(box), false);
});
