import assert from "node:assert/strict";
import test from "node:test";
import {
  checkVisual,
  deal,
  visualAttempt,
  visualExercises,
} from "../src/studio/live/visual.ts";
import { describePart } from "../src/studio/live/pointTargets.ts";

const lines = [
  "Wind pushes the sail.",
  "The sail pulls the mast.",
  "The boat moves.",
];
const parts = ["Sail", "Mast", "Boat"];
const graphic = (label, i) => ({
  id: "g" + i,
  kind: "graphic",
  label,
  box: [i * 0.3 + 0.05, 0.22, i * 0.3 + 0.29, 0.68],
});
const label = (name, i) => ({
  id: "t" + i,
  kind: "text",
  label: name,
  box: [i * 0.3 + 0.05, 0.71, i * 0.3 + 0.29, 0.83],
});
const cue = {
  scene: 2,
  atMs: 6200,
  endMs: 6150,
  language: "en-IN",
  tutor: false,
  heading: "Sailing",
  history: lines.slice(0, -1),
  phrase: lines.at(-1),
  regions: [
    ...lines.map(graphic).reverse(),
    ...parts.map(label),
    {
      id: "title",
      kind: "text",
      label: "Sailing",
      box: [0.33, 0.01, 0.73, 0.13],
    },
  ],
};
const ids = (regions) => regions.map((r) => r.id);

test("a private scene supports all four tasks with no tutor and no new data", () => {
  const snapshot = structuredClone(cue);
  const tasks = visualExercises(cue);
  assert.deepEqual(
    tasks.map((t) => t.kind),
    ["predict", "identify", "sequence", "match"],
  );
  const [predict, identify, sequence, match] = tasks;
  assert.equal(predict.lead, lines[1]);
  assert.deepEqual(ids(predict.expected), ["g2"]);
  assert.ok(!ids(predict.targets).includes("g1"));
  assert.deepEqual(ids(identify.expected), ["g2"]);
  assert.deepEqual(ids(sequence.expected), ["g0", "g1", "g2"]);
  assert.deepEqual(ids(match.targets).sort(), ["t0", "t1", "t2"]);
  assert.deepEqual(cue, snapshot);
});

test("practice grades only complete, unique, shown choices", () => {
  const [predict, identify, sequence, match] = visualExercises(cue);
  for (const bad of [[], ["g0", "g1"], ["g0", "g1", "g1"], ["g0", "g1", "g3"]])
    assert.equal(checkVisual(sequence, bad), undefined);
  assert.deepEqual(checkVisual(sequence, ["g1", "g0", "g2"]), [
    false,
    false,
    true,
  ]);
  assert.equal(checkVisual(identify, ["t2"]), undefined);
  assert.equal(checkVisual(predict, ["g1"]), undefined);
  assert.deepEqual(checkVisual(identify, ["g0"]), [false]);
  assert.deepEqual(checkVisual(match, ids(match.expected)), [true, true, true]);
});

test("a second deal cannot mutate first-try evidence or reorder the expected chronology", () => {
  const tasks = visualExercises(cue);
  const snapshot = structuredClone(tasks);
  for (const task of deal(deal(tasks))) {
    if (task.kind === "sequence")
      assert.deepEqual(ids(task.expected), ["g0", "g1", "g2"]);
    const checks = checkVisual(task, ids(task.expected));
    assert.ok(checks.every(Boolean));
    const record = visualAttempt(cue, task, checks, describePart);
    assert.equal(record.correct, true);
    assert.equal(record.scene, 2);
    assert.equal(record.atMs, 6200);
    assert.deepEqual(record.regionIds, ids(task.expected));
    assert.ok(record.prompt && record.answer);
    assert.ok(!("picks" in record));
  }
  assert.deepEqual(tasks, snapshot);
  const result = visualAttempt(cue, tasks[0], [false], describePart);
  assert.equal(result.correct, false);
  assert.equal(result.answer, lines[2]);
  assert.ok(result.prompt.includes(lines[1]));
});

test("skip partial lines, words without a drawn cue and repeated phrases", () => {
  const partial = { ...cue, atMs: 6100 };
  const tasks = visualExercises(partial);
  assert.deepEqual(
    tasks.map((t) => t.kind),
    ["identify", "sequence", "match"],
  );
  assert.deepEqual(ids(tasks[1].expected), ["g0", "g1"]);
  assert.deepEqual(
    visualExercises({ ...partial, phrase: lines[0] }).map((t) => t.kind),
    ["match"],
  );
  const repeated = { ...cue, history: [lines[0], lines[0].toUpperCase()] };
  assert.deepEqual(
    visualExercises(repeated).map((t) => t.kind),
    ["match"],
  );
  assert.deepEqual(visualExercises({ ...cue, regions: [] }), []);
  assert.deepEqual(
    visualExercises({
      ...cue,
      phrase: "",
      history: [],
      regions: [graphic("unspoken", 0)],
    }),
    [],
  );
});

test("choose a distinct piece per line without requiring a tap on overlapping boxes", () => {
  const giant = { ...graphic(lines[1], 1), box: [0, 0, 1, 1] };
  const other = {
    ...graphic(lines[0], 0),
    id: "tiny",
    box: [0.51, 0.2, 0.52, 0.3],
  };
  assert.deepEqual(
    visualExercises({ ...cue, regions: [giant, graphic(lines[2], 2)] }),
    [],
  );
  const tasks = visualExercises({
    ...cue,
    regions: [giant, other, graphic(lines[0], 0), graphic(lines[2], 2)],
  });
  const sequence = tasks.find((t) => t.kind === "sequence");
  assert.deepEqual(ids(sequence.expected), ["g0", "g2"]);
  const duplicate = { ...graphic(lines[0], 1), id: "split" };
  const repeated = visualExercises({
    ...cue,
    regions: [graphic(lines[0], 0), duplicate],
  });
  assert.deepEqual(repeated, []);
});

test("match unambiguous original labels in their own script and keep the title visible", () => {
  const labels = ["ढलान", "कंकड़", "पत्थर"].map(label);
  const [task] = visualExercises({ ...cue, heading: "ढलान", regions: labels });
  assert.equal(task.kind, "match");
  assert.deepEqual(ids(task.targets).sort(), ["t1", "t2"]);
  const result = visualAttempt(cue, task, [false, true], describePart);
  assert.match(result.answer, /कंकड़/);
  assert.match(result.answer, /पत्थर/);
  assert.deepEqual(
    visualExercises({ ...cue, regions: ["Stem", " stem ", "Leaf"].map(label) }),
    [],
  );
});

test("an ambiguous or empty lead-in cannot become a prediction", () => {
  for (const history of [
    [lines[0], "", ""],
    [lines[0], "also", "also"],
  ]) {
    const tasks = visualExercises({ ...cue, history });
    assert.ok(!tasks.some((t) => t.kind === "predict"));
  }
});

test("revision answers distinguish two labels in the same part of the board", () => {
  const [task] = visualExercises({
    ...cue,
    regions: [
      { ...label("Tide", 0), box: [0.03, 0.74, 0.13, 0.84] },
      { ...label("Shore", 1), box: [0.17, 0.74, 0.27, 0.84] },
    ],
  });
  const answer = visualAttempt(cue, task, [true, true], describePart).answer;
  assert.match(answer, /Tide .*8% across/);
  assert.match(answer, /Shore .*22% across/);
});
