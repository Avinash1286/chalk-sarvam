import assert from "node:assert/strict";
import test from "node:test";
import {
  width,
  height,
  layoutBoard,
  visiblePath,
} from "../src/studio/live/geometry.ts";

const measure = (text, size) => ({
  width: Array.from(text).length * size * 0.5,
  ascent: size * 0.75,
  descent: size * 0.21,
});
const step = (...draw) => ({
  heading: "Example",
  say: "Follow the arrow.",
  draw,
});
const ink = (kind, points, text = "") => ({
  kind,
  color: "blue",
  points,
  text,
});
const label = (text, x, y) => ink("text", [x, y], text);

test("pen advances by distance and respects bends, repeated points and replay", () => {
  const [frame] = layoutBoard(
    [
      step(
        ink("line", [0, 0, 0, 0, 10, 0, 10, 90]),
        ink("arrow", [10, 90, 10, 190]),
      ),
    ],
    measure,
  );
  const [line, arrow] = frame.strokes;
  assert.equal(frame.length, 200);
  assert.deepEqual(visiblePath(line, 0), []);
  assert.deepEqual(visiblePath(line, 50), [
    [0, 0],
    [10, 0],
    [10, 40],
  ]);
  assert.equal(visiblePath(line, 100), line.path);
  assert.deepEqual(visiblePath(line, 5), [
    [0, 0],
    [5, 0],
  ]);
  assert.notEqual(visiblePath(arrow, 90), arrow.path);
  assert.equal(visiblePath(arrow, 100 - 1e-12), arrow.path);
  assert.deepEqual(arrow.tip[1], arrow.path.at(-1));
  assert.ok(arrow.tip[0][0] < 10 && arrow.tip[2][0] > 10);
  assert.ok(arrow.tip[0][1] < 190 && arrow.tip[2][1] < 190);
});

test("shapes and contours close once, curves preserve landmarks without overshoot", () => {
  const rect = [20, 20, 90, 55];
  const triangle = [20, 20, 90, 55, 20, 55, 20, 20];
  const [frame] = layoutBoard(
    [
      step(
        ink("box", rect),
        ink("oval", rect),
        ink("shape", triangle),
        ink("contour", triangle),
        ink("curve", [20, 20, 21, 55, 90, 54]),
      ),
    ],
    measure,
  );
  const [box, oval, shape, contour, curve] = frame.strokes;
  for (const stroke of [box, oval, shape, contour]) {
    assert.ok(stroke.closed);
    assert.deepEqual(stroke.path.at(-1), stroke.path[0]);
    assert.notDeepEqual(stroke.path.at(-2), stroke.path[0]);
  }
  assert.equal(box.length, 210);
  assert.equal(shape.path.length, 4);
  assert.equal(curve.closed, false);
  assert.ok(curve.path.some(([x, y]) => x === 21 && y === 55));
  for (const { path } of frame.strokes)
    for (const [x, y] of path)
      assert.ok(
        x >= 20 - 1e-6 && x <= 90 + 1e-6 && y >= 20 - 1e-6 && y <= 55 + 1e-6,
      );
  assert.ok(oval.path.some(([x]) => x === 90));
});

test("new annotations avoid existing marks and never displace earlier labels", () => {
  const first = step(
    ink("arrow", [90, 300, 910, 300]),
    label("Signal", 500, 300),
  );
  const earlier = layoutBoard([first], measure)[0];
  const { y, h } = earlier.text[0];
  assert.ok(y + h < 300 || y > 300);
  const second = step(
    ink("line", [500, 0, 500, 600]),
    label("कैल्शियम आयन", 500, 300),
    label("డెండ్రైట్స్", 500, 300),
    label("Neurotransmitter release at the synapse", 1000, 600),
    label("Next cell", 0, 0),
  );
  const scene = layoutBoard([first, second], measure);
  assert.deepEqual(scene[0], earlier);
  const labels = scene.flatMap((s) => s.text);
  assert.deepEqual(
    labels.map((s) => s.lines.join(" ")),
    ["Signal", ...second.draw.slice(1).map((d) => d.text)],
  );
  assert.ok(labels.some((s) => s.leader));
  for (const [i, label] of labels.entries()) {
    const { x, y, w, h } = label;
    assert.ok(x >= 0 && y >= 0 && x + w <= width && y + h <= height);
    for (const other of labels.slice(i + 1))
      assert.ok(
        x + w <= other.x ||
          other.x + other.w <= x ||
          y + h <= other.y ||
          other.y + other.h <= y,
      );
  }
});

test("discard degenerate paths and incomplete coordinates without poisoning the cue", () => {
  const [frame] = layoutBoard(
    [
      step(
        ink("line", [40, 40, 40, 40]),
        ink("box", [45, 80, 20, 50]),
        ink("arrow", [0, 0, Infinity, 20]),
        ink("shape", [0, 10, 15, 15]),
        ink("curve", [1, 2, 3, 4, 5]),
        label("", 10, 10),
        label("Outside", -5, 20),
        ink("text", [10], "Partial"),
        ink("line", [0, 0, 30, 40]),
        label("Complete", 100, 100),
      ),
    ],
    measure,
  );
  assert.equal(frame.length, 50);
  assert.equal(frame.strokes.length, 1);
  assert.deepEqual(
    frame.text.map((t) => t.lines),
    [["Complete"]],
  );
});

test("repeated ink does not redraw a label in another position", () => {
  const item = label("Calcium", 120, 120);
  const board = layoutBoard(
    [step(item), step({ ...item, color: "green" }, label("Vesicle", 640, 120))],
    measure,
  );
  assert.deepEqual(
    board.map((row) => row.text.length),
    [1, 1],
  );
});
