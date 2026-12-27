import assert from "node:assert/strict";
import test from "node:test";
import { partsAt, describePart } from "../src/studio/live/pointTargets.ts";

const graphic = {
  kind: "graphic",
  label: "Calcium",
  box: [0.1, 0.1, 0.65, 0.5],
};
const label = { kind: "text", label: "Calcium", box: [0.2, 0.2, 0.3, 0.3] };
const other = { kind: "graphic", label: "", box: [0.7, 0.7, 0.9, 0.9] };
const parts = [graphic, label, other];

test("a tap on overlapping visible parts keeps every candidate, even for duplicate cues", () => {
  for (const frame of [
    { left: 8, top: 120, width: 304, height: 171 },
    { left: 126, top: -340, width: 1600, height: 900 },
  ]) {
    const at = (x, y) =>
      partsAt(
        parts,
        frame,
        frame.left + frame.width * x,
        frame.top + frame.height * y,
      );
    assert.deepEqual(at(0.25, 0.25), [graphic, label]);
    assert.deepEqual(at(0.4, 0.35), [graphic]);
    assert.deepEqual(at(0.75, 0.75), [other]);
    assert.deepEqual(at(0.25, 0.9), []);
  }
});
test("empty frames and points beyond a cropped viewport do not invent hits", () => {
  assert.deepEqual(
    partsAt(parts, { left: 0, top: 0, width: 0, height: 0 }, 0, 0),
    [],
  );
  assert.deepEqual(
    partsAt(parts, { left: 80, top: 120, width: 160, height: 90 }, 75, 125),
    [],
  );
});
test("a location and kind distinguish identical labels or missing cue text", () => {
  assert.equal(describePart(graphic), "Drawing · top center");
  assert.equal(describePart(label), "Label · top left");
  assert.equal(describePart(other), "Drawing · bottom right");
});
