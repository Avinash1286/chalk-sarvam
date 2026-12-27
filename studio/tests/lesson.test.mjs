import test from "node:test";
import assert from "node:assert/strict";
import { historyAt, remember, newSession } from "../src/studio/live/lesson.ts";

test("memory is scoped to the player, free of future cues and bounded", () => {
  const session = newSession();
  for (let i = 0; i <= 10; i++)
    remember(session, { question: "Q" + i, answer: "A", atMs: i * 1000 });
  assert.equal(session.notes.length, 8);
  assert.deepEqual(historyAt(newSession(), 10000), {
    memory: [],
    previous: [],
  });
  assert.deepEqual(historyAt(session, 0).previous, [
    { question: "Q0", answer: "A" },
  ]);
  const { memory, previous } = historyAt(session, 10000, {
    question: "Q11",
    answer: "Interrupted",
  });
  assert.deepEqual(
    memory.map((x) => x.question),
    ["Q0", "Q5", "Q6", "Q7"],
  );
  assert.deepEqual(
    previous.map((x) => x.question),
    ["Q8", "Q9", "Q10", "Q11"],
  );
  assert.equal(session.notes.at(-1).question, "Q10");
});
