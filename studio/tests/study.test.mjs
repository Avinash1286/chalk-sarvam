import test from "node:test";
import assert from "node:assert/strict";
import {
  attachNotes,
  prepareStudy,
  restoreNotes,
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
