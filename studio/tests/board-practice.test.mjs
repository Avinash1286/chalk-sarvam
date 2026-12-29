import test from "node:test";
import assert from "node:assert/strict";
import {
  coordinate,
  findEdge,
  GRID,
  SAMPLE,
  pixelSources,
  visiblePracticeCue,
} from "../src/studio/live/draw/practiceGeometry.ts";
import { practiceCopy } from "../src/studio/live/draw/practiceCopy.ts";

function picture(tone) {
  const rgb = new Uint8ClampedArray(SAMPLE * SAMPLE * 4);
  for (let y = 0; y < SAMPLE; ++y)
    for (let x = 0; x < SAMPLE; ++x) {
      const value = tone(x, y);
      rgb.set([value, value, value, 255], 4 * (y * SAMPLE + x));
    }
  return rgb;
}

test("use only revealed drawings and keep the scene heading out of a pixel crop", () => {
  const visible = {
    kind: "graphic",
    box: [0.15, 0.08, 0.49, 0.88],
    atMs: 1550,
  };
  const cue = {
    atMs: 1550,
    phrase: "Each pixel has its own brightness.",
    heading: "Light and shade",
    history: [],
    regions: [
      { kind: "text", label: "Light and shade", box: [0.32, 0, 0.68, 0.19] },
      visible,
      { kind: "graphic", box: [0.55, 0.55, 1, 0.89], atMs: 1551 },
      { kind: "graphic", box: [-0.3, 0, 0.45, 1] },
      { kind: "graphic", box: [0.2, 0.5, 0.9, 0.49] },
    ],
  };
  const paused = visiblePracticeCue(cue);
  assert.equal(paused.regions.length, 2);
  assert.deepEqual(pixelSources(paused)[0].box, [0.15, 0.19, 0.49, 0.88]);
  assert.equal(visible.box[1], 0.08);
  assert.equal(
    pixelSources({ ...paused, phrase: "The leaf captures sunlight." }).length,
    0,
  );
  assert.equal(pixelSources({ ...paused, phrase: "पिक्सेल का रंग" }).length, 1);
  assert.equal(
    pixelSources({ ...paused, regions: [cue.regions[0]] }).length,
    0,
  );
});

test("edge answers use all adjacent contrasts in this exact patch without wrapping rows", () => {
  const tone = (x, y) => (x < 7 + Math.round(y / 2) ? 10 : 220);
  const sample = findEdge(picture(tone), 2, 4);
  assert.ok(sample);
  const l = sample.x * SAMPLE,
    t = sample.y * SAMPLE;
  assert.ok(
    l >= 2 && t >= 4 && l + GRID <= SAMPLE - 2 && t + GRID <= SAMPLE - 4,
  );
  const expected = new Set();
  for (let y = 0; y < GRID; ++y)
    for (let x = 0; x < GRID; ++x) {
      const value = tone(l + x, t + y);
      const i = y * GRID + x;
      assert.equal(
        sample.colors[i],
        "rgb(" + [value, value, value].join(", ") + ")",
      );
      for (const [u, v] of [
        [1, 0],
        [-1, 0],
        [0, -1],
        [0, 1],
      ]) {
        const xx = x + u,
          yy = y + v;
        if (
          xx >= 0 &&
          yy >= 0 &&
          xx < GRID &&
          yy < GRID &&
          value !== tone(l + xx, t + yy)
        )
          expected.add(i);
      }
    }
  assert.deepEqual(sample.correct, expected);
  assert.ok(expected.size > 1 && expected.size < GRID * GRID);
});

test("do not invent a correct answer on blank, busy or artificially padded pictures", () => {
  assert.equal(findEdge(picture(() => 218)), undefined);
  assert.equal(findEdge(picture((x, y) => ((x + y) % 2) * 255)), undefined);
  const padded = picture((x) => (x < 8 || x >= SAMPLE - 8 ? 255 : 0));
  assert.ok(findEdge(padded));
  assert.equal(findEdge(padded, 8, 0), undefined);
});

test("spoken coordinates resolve to the same squares as pointer and keyboard input", () => {
  assert.equal(coordinate("A1"), 0);
  assert.equal(coordinate("cell B four."), 25);
  assert.equal(coordinate("Row four, column two!"), 25);
  assert.equal(coordinate("h 8"), 63);
  assert.equal(coordinate("C9"), undefined);
  assert.equal(coordinate("Why is square G3 dark?"), undefined);
});

test("lesson language controls activity instructions and feedback", () => {
  const en = practiceCopy("en-IN");
  for (const code of [
    "hi",
    "bn",
    "ta",
    "te",
    "mr",
    "gu",
    "kn",
    "ml",
    "pa",
    "od",
  ]) {
    const language = practiceCopy(code + "-IN");
    assert.ok(language.edgeHint && language.connectHint && language.tapHint);
    assert.notEqual(language.edgeHint, en.edgeHint);
  }
  assert.deepEqual(practiceCopy("unknown"), en);
});
