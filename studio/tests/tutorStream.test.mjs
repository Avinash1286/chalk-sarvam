import test from "node:test";
import assert from "node:assert/strict";
import { answerNotes, startOutline, stream } from "../src/studio/live/turn.ts";
import {
  dictation,
  resultFor,
} from "../src/studio/live/teachBack.ts";

test("the opening stroke waits when paused and hands its progress to speech", (t) => {
  let tick;
  const originalFrame = globalThis.requestAnimationFrame;
  const originalCancel = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = (run) => { tick = run; return 8; };
  globalThis.cancelAnimationFrame = () => { tick = undefined; };
  t.after(() => {
    if (originalFrame) globalThis.requestAnimationFrame = originalFrame;
    else delete globalThis.requestAnimationFrame;
    if (originalCancel) globalThis.cancelAnimationFrame = originalCancel;
    else delete globalThis.cancelAnimationFrame;
  });
  let rate = 0;
  const progress = [];
  const finish = startOutline(
    new AbortController().signal,
    (f) => progress.push(f),
    () => rate,
  );
  // Use integral frame times so the synthetic 100 ms delta is exact.
  const now = Math.ceil(performance.now());
  tick(now + 100);
  rate = 1;
  tick(now + 200);
  tick(now + 900);
  assert.deepEqual(progress, [0, 0.02, 0.08]);
  assert.equal(finish(), 0.08);
  assert.equal(tick, undefined);
});

function simulate(
  t,
  frames,
  signal = new AbortController().signal,
  intent = "ask",
) {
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
  return stream("lesson", { question: "Why?", intent }, signal);
}
const first = { type: "step", step: { heading: "पानी" }, audioPending: true };
const audio = { type: "audio", pcm: "AAE=" };
const done = { type: "done", timings: { firstStepMs: 12, firstAudioMs: 42 } };

test("dictation keeps typed text, replaces partials and respects utterance order", () => {
  const add = dictation("The light bends.");
  assert.equal(add("9", "पानी से"), "The light bends. पानी से");
  assert.equal(add("10", "क्यों?"), "The light bends. पानी से क्यों?");
  assert.equal(
    add("9", "पानी से हवा में।"),
    "The light bends. पानी से हवा में। क्यों?",
  );
  assert.equal(dictation("")("0", "Fresh"), "Fresh");
});

const feedback = {
  strength: "You noticed the effect.",
  misconception: "",
  omission: "What happens to the ray?",
  retry: "Try explaining the boundary.",
  source: {
    scene: 2,
    atMs: 6200,
    endMs: 7200,
    text: "The ray changes direction.",
  },
};
test("a teach-back streams ink and speech, emitting only lesson evidence and flags for progress", async (t) => {
  const frames = [first, audio, { ...done, feedback }];
  const parts = await Array.fromAsync(
    simulate(t, frames, undefined, "teach_back"),
  );
  assert.deepEqual(parts, frames);
  assert.deepEqual(resultFor("lesson", 2, parts.at(-1).feedback), {
    lessonId: "lesson",
    attempt: 2,
    hasMisconception: false,
    hasStrength: true,
    hasOmission: true,
    scene: 2,
    atMs: 6200,
    evidence: feedback.source.text,
  });
});
test("a drawing without assessment cannot count toward teach-back progress", async (t) => {
  await assert.rejects(
    Array.fromAsync(simulate(t, [first, audio, done], undefined, "teach_back")),
  );
});
test("a teach-back completion cannot be mistaken for a live answer", async (t) => {
  await assert.rejects(
    Array.fromAsync(simulate(t, [first, audio, { ...done, feedback }])),
  );
});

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

test("finished note searches disclose only the pages consulted for this answer", async (t) => {
  const result = { ...done, noteSearch: "semantic", notePages: [7, 2, 7] };
  const parts = await Array.fromAsync(simulate(t, [first, audio, result]));
  assert.deepEqual(parts.at(-1), result);
  assert.match(answerNotes(parts.at(-1)), /pages 7, 2 of your PDF/);
  assert.match(
    answerNotes({ ...done, noteSearch: "local", notePages: [12] }),
    /page 12 of your PDF/,
  );
  assert.equal(answerNotes(done), "");
});
test("missing pages and semantic fallback never imply an unsupported citation", () => {
  assert.match(
    answerNotes({ ...done, noteSearch: "fallback", notePages: [2] }),
    /Semantic search was unavailable.*local matches.*page 2/,
  );
  assert.match(
    answerNotes({ ...done, noteSearch: "fallback", notePages: [] }),
    /local matches.*No matching passage/,
  );
  assert.match(
    answerNotes({ ...done, noteSearch: "local", notePages: [] }),
    /No matching passage/,
  );
  const unavailable = answerNotes({
    ...done,
    noteSearch: "unavailable",
    notePages: [91],
  });
  assert.match(unavailable, /PDF is unavailable/);
  assert.doesNotMatch(unavailable, /91/);
});
test("an interruption cannot attach a buffered completion to a replacement board", async (t) => {
  const interrupted = new AbortController();
  const parts = simulate(
    t,
    [first, audio, { ...done, notePages: [3] }],
    interrupted.signal,
  );
  await parts.next();
  await parts.next();
  interrupted.abort();
  await assert.rejects(parts.next(), { name: "AbortError" });
});
