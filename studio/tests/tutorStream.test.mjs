import test from "node:test";
import assert from "node:assert/strict";
import { stream } from "../src/studio/live/turn.ts";

function simulate(t, frames) {
  let requests = 0;
  const body = new ReadableStream({
    start(controller) {
      // Split across field names, JSON, line breaks and multibyte characters.
      const wire = new TextEncoder().encode(
        frames.map((row) => JSON.stringify(row) + "\n").join(""),
      );
      for (let i = 0; i < wire.length; i += 3)
        controller.enqueue(wire.slice(i, i + 3));
      controller.close();
    },
  });
  t.mock.method(globalThis, "fetch", async (url, init) => {
    requests++;
    assert.equal(url, "/v1/jobs/lesson/tutor");
    assert.equal(init.method, "POST");
    return new Response(body);
  });
  t.after(() => assert.equal(requests, 1));
  return stream("lesson", { question: "Why?" }, new AbortController().signal);
}
const first = { type: "step", step: { heading: "पानी" }, audioPending: true };
const audio = { type: "audio", pcm: "AAE=" };
const done = { type: "done", timings: { firstStepMs: 12, firstAudioMs: 42 } };

test("a spoken drawing reaches the player before the PCM packet, with private timing samples", async (t) => {
  const parts = simulate(t, [first, audio, done]);
  assert.deepEqual((await parts.next()).value, first);
  assert.equal(performance.getEntriesByName("chalk.tutor.audio").length, 0);
  assert.deepEqual((await parts.next()).value, audio);
  assert.deepEqual((await parts.next()).value, done);
  assert.equal((await parts.next()).done, true);
  assert.equal(
    Math.round(
      performance.getEntriesByName("chalk.tutor.workerAudio")[0].duration,
    ),
    42,
  );
});
test("speech failure can fall back to paced text before another step", async (t) => {
  const frames = [
    first,
    { type: "audio" },
    { type: "step", step: { heading: "Another" } },
    { type: "done" },
  ];
  assert.deepEqual(await Array.fromAsync(simulate(t, frames)), frames);
  assert.equal(
    performance.getEntriesByName("chalk.tutor.workerAudio").length,
    0,
  );
});

for (const [reason, events] of Object.entries({
  "a dangling phrase": [first, done],
  "two steps without audio": [first, first],
  "audio without a step": [audio],
  "an early end": [first, audio],
  "an empty answer": [done],
  "a worker failure": [{ type: "error" }],
}))
  test("no retry on " + reason, async (t) => {
    await assert.rejects(Array.fromAsync(simulate(t, events)));
  });
