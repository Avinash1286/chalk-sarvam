import test from "node:test";
import assert from "node:assert/strict";
import {
  attachNotes,
  maxConcepts,
  prepareStudy,
  restoreNotes,
  visibleConcepts,
} from "../src/studio/study.ts";

const pdf = { id: "notes", title: "Study notes.pdf", pages: 4, createdAt: 400 };
const data = {
  ...pdf,
  status: "ready",
  concepts: [
    { id: "c1", pages: [1, 2] },
    { id: "c2", pages: [2, 3] },
  ],
  pages: Array.from({ length: 4 }, (_, i) => ({
    number: i + 1,
    text: "Private content",
  })),
};
function prepare(options) {
  const notes = attachNotes(data, pdf, null);
  return prepareStudy({
    ...notes,
    selection: { ...notes.selection, ...options },
  });
}
test("recommended selection sends no source text and preserves optional page edges", () => {
  assert.deepEqual(prepare().study, {
    document: "notes",
    mode: "overview",
    concepts: [],
  });
  assert.deepEqual(
    prepare({ first: 2, mode: "deep", concepts: ["c2", "c1"] }).study,
    {
      document: "notes",
      mode: "deep",
      first: 2,
      last: 4,
      concepts: ["c1", "c2"],
    },
  );
  assert.equal(prepare({ last: 3 }).study.first, 1);
});
test("only analyzed attachments with a valid source in range can generate", () => {
  for (const status of ["idle", "queued", "running", "failed"]) {
    assert.equal(
      prepareStudy(attachNotes({ ...data, status }, pdf, null)).study,
      undefined,
    );
  }
  for (const invalid of [
    { first: 0 },
    { last: 5 },
    { first: 2, last: 1 },
    { first: 4 },
    { last: 1, concepts: ["c2"] },
    { concepts: ["c3"] },
    { concepts: ["c1", "c1"] },
  ])
    assert.ok(prepare(invalid).issue);
});
test("pending selection survives refresh and cannot contaminate a different document", () => {
  const previous = prepare({
    mode: "revision",
    first: 1,
    concepts: ["c1"],
  }).study;
  const restored = restoreNotes(previous);
  assert.equal(prepareStudy(restored).study, undefined);
  assert.deepEqual(
    prepareStudy(attachNotes(data, pdf, restored)).study,
    previous,
  );
  assert.deepEqual(
    prepareStudy(
      attachNotes({ ...data, id: "other" }, { ...pdf, id: "other" }, restored),
    ).study,
    { document: "other", mode: "overview", concepts: [] },
  );
});
test("a narrow page filter only hides unchecked concepts outside the range", () => {
  const notes = attachNotes(data, pdf, null);
  notes.selection.first = 3;
  assert.deepEqual(visibleConcepts(notes), [data.concepts[1]]);
  notes.selection.concepts = ["c1"];
  assert.deepEqual(visibleConcepts(notes), data.concepts);
  assert.match(prepareStudy(notes).issue, /outside the page range/);
  delete notes.selection.first;
  assert.deepEqual(prepareStudy(notes).study.concepts, ["c1"]);
});
test("recommended coverage stays available when more than 28 concepts match", () => {
  const concepts = Array.from({ length: 29 }, (_, i) => ({
    id: "topic-" + i,
    pages: [1],
  }));
  const notes = attachNotes({ ...data, concepts }, pdf, null);
  assert.equal(maxConcepts, 28);
  assert.equal(visibleConcepts(notes).length, 29);
  assert.deepEqual(prepareStudy(notes).study.concepts, []);
  notes.selection.concepts = concepts.map((c) => c.id);
  assert.match(prepareStudy(notes).issue, /up to 28/);
  notes.selection.concepts.pop();
  assert.equal(prepareStudy(notes).study.concepts.length, 28);
});
