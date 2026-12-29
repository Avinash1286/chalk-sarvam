import test from "node:test";
import assert from "node:assert/strict";
import { LiveSound } from "../src/studio/live/sound.ts";

function audio(t) {
  const contexts = [];
  const speakers = [];
  const worklets = [];
  const frames = new Set();
  const stub = (object, key, value) => {
    const previous = Object.getOwnPropertyDescriptor(object, key);
    Object.defineProperty(object, key, { configurable: true, value });
    t.after(() => {
      if (previous) Object.defineProperty(object, key, previous);
      else delete object[key];
    });
  };
  class Context {
    currentTime = 0;
    timestamp = 0;
    audioWorklet = {
      addModule: async (url) => assert.equal(url, "/voice-capture.js"),
    };
    constructor({ sampleRate = 48000 } = {}) {
      this.sampleRate = sampleRate;
      contexts.push(this);
    }
    async resume() {
      this.state = "running";
    }
    async close() {
      this.state = "closed";
    }
    getOutputTimestamp() {
      return { contextTime: this.timestamp };
    }
    createBuffer(channels, length, rate) {
      assert.equal(channels, 1);
      const samples = new Float32Array(length);
      return { duration: length / rate, getChannelData: () => samples };
    }
    createMediaStreamSource() {
      return { connect() {}, disconnect() {} };
    }
    createBufferSource() {
      const source = {
        connect() {},
        disconnect() {},
        start() {},
        stop() {
          this.stopped = true;
        },
      };
      speakers.push(source);
      return source;
    }
  }
  class Worklet {
    port = {
      close() {
        this.closed = true;
      },
    };
    constructor(context, name, options) {
      assert.equal(context.sampleRate, 16000);
      assert.equal(name, "voice-capture");
      assert.equal(options.numberOfOutputs, 0);
      assert.equal(options.channelCount, 1);
      worklets.push(this);
    }
    disconnect() {}
  }
  stub(globalThis, "AudioContext", Context);
  stub(globalThis, "AudioWorkletNode", Worklet);
  stub(globalThis, "requestAnimationFrame", (cb) => frames.add(cb) && cb);
  stub(globalThis, "cancelAnimationFrame", (cb) => frames.delete(cb));
  const track = {
    readyState: "live",
    stop() {
      this.readyState = "ended";
    },
  };
  const stream = { getTracks: () => [track], getAudioTracks: () => [track] };
  const devices = {
    getUserMedia: async ({ audio }) => {
      assert.equal(audio.echoCancellation, true);
      assert.equal(audio.noiseSuppression, true);
      return stream;
    },
  };
  stub(navigator, "mediaDevices", devices);
  const sound = new LiveSound();
  t.after(() => sound.close());
  return {
    sound,
    contexts,
    speakers,
    frames,
    worklets,
    track,
    devices,
    stream,
  };
}

const pcm = Buffer.from([0, 128, 0, 192, 0, 0, 0, 64, 255, 127]).toString(
  "base64",
);

test("playback uses the device clock and decodes signed little-endian 24 kHz mono", async (t) => {
  const { sound, contexts, speakers, frames } = audio(t);
  await sound.unlock();
  const output = contexts[0];
  const progress = [];
  const playing = sound.play(pcm, (p) => progress.push(p));
  const source = speakers[0];
  const { duration, getChannelData } = source.buffer;
  assert.equal(duration, 5 / 24000);
  assert.deepEqual(Array.from(getChannelData(0)), [
    -1,
    -0.5,
    0,
    0.5,
    32767 / 32768,
  ]);
  output.currentTime = duration;
  output.timestamp = duration / 2;
  [...frames][0]();
  source.onended();
  await playing;
  assert.deepEqual(progress, [0, 0.5, 1]);
  assert.equal(frames.size, 0);
  sound.close();
  assert.equal(output.state, "closed");
});

test("barge-in and replacement release each phrase without advancing stale drawings", async (t) => {
  const { sound, speakers, frames } = audio(t);
  await sound.unlock();
  const progress = [];
  const first = sound.play(pcm, (p) => progress.push(p));
  const delayedEnd = speakers[0].onended;
  const delayedFrame = [...frames][0];
  const second = sound.play(pcm, (p) => progress.push(p));
  await first;
  assert.equal(speakers[0].stopped, true);
  delayedEnd();
  delayedFrame();
  assert.equal(frames.size, 1);
  sound.stop();
  await second;
  assert.equal(speakers[1].stopped, true);
  assert.equal(frames.size, 0);
  assert.deepEqual(progress, [0, 0]);
});

test("incomplete or locked speech cannot start playback", async (t) => {
  const { sound, speakers } = audio(t);
  await assert.rejects(sound.play(pcm, assert.fail), {
    name: "NotAllowedError",
  });
  await sound.unlock();
  for (const data of ["", "AA==", "!"])
    await assert.rejects(sound.play(data, assert.fail));
  assert.equal(speakers.length, 0);
});

test("a failed drawing can't leave narration playing without a board", async (t) => {
  const { sound, speakers, frames } = audio(t);
  await sound.unlock();
  await assert.rejects(
    sound.play(pcm, () => {
      throw new Error("Canvas unavailable");
    }),
    /Canvas unavailable/,
  );
  assert.equal(speakers[0].stopped, true);
  assert.equal(frames.size, 0);
});

test("mic frames form distinct 100 ms PCM packets while playback is interrupted", async (t) => {
  const { sound, contexts, worklets, track } = audio(t);
  const chunks = [];
  await sound.unlock();
  await sound.listen((chunk) => chunks.push(chunk), assert.fail);
  const playing = sound.play(pcm, () => {});
  sound.stop();
  await playing;
  const port = worklets[0].port;
  const frame = port.onmessage;
  const data = new Float32Array(128);
  data.set([-2, -0.5, 0.5, 2]);
  for (let i = 0; i < 25; i++) frame({ data });
  assert.deepEqual(
    chunks.map((c) => c.byteLength),
    [3200, 3200],
  );
  assert.notEqual(chunks[0], chunks[1]);
  const view = new DataView(chunks[0]);
  assert.deepEqual(
    [0, 2, 4, 6].map((i) => view.getInt16(i, true)),
    [-32768, -16384, 16384, 32767],
  );
  assert.equal(new DataView(chunks[1]).getInt16(128, true), -32768);
  sound.stopListening();
  assert.equal(track.readyState, "ended");
  assert.equal(port.closed, true);
  assert.deepEqual(
    contexts.map((c) => c.state),
    ["running", "closed"],
  );
  frame({ data: new Float32Array(1600) });
  assert.equal(chunks.length, 2);
});

test("ending dictation recovers the last packet once with silence after the final sample", async (t) => {
  const { sound, worklets, track } = audio(t);
  const chunks = [];
  await sound.listen((chunk) => chunks.push(chunk), assert.fail);
  const samples = new Float32Array(1602);
  samples.set([0.5, -0.5], 1600);
  worklets[0].port.onmessage({ data: samples });
  const tail = sound.stopListening();
  assert.equal(track.readyState, "ended");
  assert.equal(chunks.length, 1);
  assert.equal(tail.byteLength, 3200);
  assert.deepEqual([...new Uint8Array(tail, 0, 4)], [0, 64, 0, 192]);
  assert.ok(new Uint8Array(tail, 4).every((byte) => byte === 0));
  assert.equal(sound.stopListening(), undefined);
});

test("a canceled permission prompt cannot reopen the mic", async (t) => {
  const { sound, devices, stream, track, contexts } = audio(t);
  const deferred = Promise.withResolvers();
  devices.getUserMedia = () => deferred.promise;
  const pending = sound.listen(assert.fail, assert.fail);
  sound.close();
  deferred.resolve(stream);
  await assert.rejects(pending, { name: "AbortError" });
  assert.equal(track.readyState, "ended");
  assert.equal(contexts.length, 0);
});

test("a lost capture releases the mic and reports only once", async (t) => {
  const { sound, worklets, track } = audio(t);
  let failures = 0;
  await sound.listen(assert.fail, () => failures++);
  const late = track.onended;
  worklets[0].onprocessorerror();
  late();
  assert.equal(failures, 1);
  assert.equal(track.readyState, "ended");
});
