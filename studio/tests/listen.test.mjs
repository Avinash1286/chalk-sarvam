import test from "node:test";
import assert from "node:assert/strict";
import { echo, listen } from "../src/studio/live/listen.ts";
test("reject likely acoustic feedback while allowing a fresh interruption", () => {
  assert.ok(echo("Calcium enters", "Calcium enters the cell."));
  assert.ok(echo("न्यूरॉन", "न्यूरॉन कैसे काम करते हैं?"));
  assert.equal(echo("Can we pause?", "Calcium enters the cell."), false);
  assert.equal(
    echo("What if calcium can't enter?", "Calcium enters the cell."),
    false,
  );
});

async function microphone(t) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const frames = [],
    transcripts = [],
    stopped = [];
  const tail = new ArrayBuffer(3200);
  new Uint8Array(tail)[0] = 1;
  let ws;
  class Socket {
    static OPEN = 1;
    readyState = 1;
    bufferedAmount = 0;
    constructor() {
      ws = this;
    }
    send(data) {
      frames.push(data);
    }
    close() {
      this.readyState = 3;
    }
  }
  const socket = globalThis.WebSocket;
  const location = Object.getOwnPropertyDescriptor(globalThis, "location");
  t.after(() => {
    globalThis.WebSocket = socket;
    if (location) Object.defineProperty(globalThis, "location", location);
    else delete globalThis.location;
  });
  globalThis.WebSocket = Socket;
  globalThis.location = new URL("http://127.0.0.1:8793");
  const release = t.mock.fn(() => tail);
  const close = listen(
    { listen: async () => {}, stopListening: release },
    "lesson",
    2000,
    "hi-IN",
    (...args) => transcripts.push(args),
    (reason) => stopped.push(reason),
    () => {},
  );
  const event = (type, id, text) =>
    ws.onmessage({ data: JSON.stringify({ type, id, text }) });
  await event("ready");
  return { close, ws, event, frames, release, transcripts, stopped };
}

test("finish releases the mic before collecting delayed final words in the same session", async (t) => {
  const { close, ws, event, frames, release, transcripts, stopped } =
    await microphone(t);
  await event("partial", "0", "हवा");
  const result = close.finish();
  assert.equal(release.mock.callCount(), 1);
  assert.equal(frames.length, 8);
  assert.equal(new Uint8Array(frames[0])[0], 1);
  assert.ok(
    frames
      .slice(1)
      .every((p) => p.byteLength === 3200 && !new Uint8Array(p).some(Boolean)),
  );
  assert.equal(await close.finish(), false);
  t.mock.timers.tick(600);
  await event("final", "0", "हवा में");
  await event("final", "0", "duplicate");
  await event("start", "1");
  t.mock.timers.tick(800);
  assert.equal(stopped.length, 0);
  await event("final", "1", "प्रकाश");
  t.mock.timers.tick(100);
  assert.equal(await result, true);
  assert.equal(ws.readyState, 3);
  await event("final", "2", "late");
  assert.deepEqual(transcripts, [
    ["हवा", false, "0"],
    ["हवा में", true, "0"],
    ["प्रकाश", true, "1"],
  ]);
  assert.deepEqual(stopped, [""]);
  assert.equal(release.mock.callCount(), 1);
});

for (const state of ["final", "empty", "partial", "start", "cancel", "error"]) {
  test("finish after " + state + " accepts only complete speech", async (t) => {
    const { close, ws, event, stopped } = await microphone(t);
    if (state !== "empty") await event("final", "0", "First sentence");
    const result = close.finish();
    if (state === "partial" || state === "start")
      await event(state, "1", "Next");
    if (state === "cancel") close();
    if (state === "error") ws.onerror();
    t.mock.timers.tick(1500);
    assert.equal(await result, state === "final");
    assert.equal(stopped.length, 1);
  });
}

for (const withSpeech of [true, false]) {
  test(
    "blank finals retract partial words, subsequent speech " + withSpeech,
    async (t) => {
      const { close, event, transcripts } = await microphone(t);
      await event("start", "0");
      await event("partial", "0", "discard this");
      await event("final", "0", "   ");
      await event("final", "0", "late correction");
      if (withSpeech) await event("final", "1", "हवा में");
      const result = close.finish();
      t.mock.timers.tick(1500);
      assert.equal(await result, withSpeech);
      assert.deepEqual(transcripts, [
        ["discard this", false, "0"],
        ["", true, "0"],
        ...(withSpeech ? [["हवा में", true, "1"]] : []),
      ]);
    },
  );
}

test("ordinary voice close never sends pending samples or waits for a transcript", async (t) => {
  const { close, event, frames, release, stopped } = await microphone(t);
  await event("partial", "0", "Wait");
  close();
  assert.equal(release.mock.callCount(), 1);
  assert.equal(frames.length, 0);
  assert.deepEqual(stopped, [""]);
  assert.equal(await close.finish(), false);
});
