import assert from "node:assert/strict";
import test from "node:test";
import { LiveSound } from "../src/studio/live/sound.ts";

const pcm = Buffer.alloc(24_000 * 2, 87).toString("base64");

function setup(t) {
  const sources = [];
  const players = [];
  const frames = new Set();
  const stub = (name, value) => {
    const previous = Object.getOwnPropertyDescriptor(globalThis, name);
    Object.defineProperty(globalThis, name, { configurable: true, value });
    t.after(() => {
      if (previous) Object.defineProperty(globalThis, name, previous);
      else delete globalThis[name];
    });
  };
  const clock = { currentTime: 1, audible: 1 };
  stub("requestAnimationFrame", (fn) => frames.add(fn) && fn);
  stub("cancelAnimationFrame", (fn) => frames.delete(fn));
  stub(
    "AudioContext",
    class {
      state = "running";
      resume() {}
      close() {}
      get currentTime() {
        return clock.currentTime;
      }
      getOutputTimestamp() {
        return { contextTime: clock.audible };
      }
      createBuffer(_, length) {
        return { getChannelData: () => new Float32Array(length) };
      }
      createBufferSource() {
        const source = {
          start(_, offset) {
            this.offset = offset;
          },
          stop() {
            this.stopped = true;
          },
          connect() {
            this.connected = true;
          },
          disconnect() {
            this.connected = false;
          },
        };
        sources.push(source);
        return source;
      }
    },
  );
  stub(
    "Audio",
    class {
      constructor(url) {
        this.url = url;
        players.push(this);
      }
      play() {
        this.paused = false;
        this.pending = Promise.withResolvers();
        return this.pending.promise;
      }
      pause() {
        this.paused = true;
        this.pending.reject(new DOMException("Interrupted", "AbortError"));
      }
      removeAttribute(name) {
        assert.equal(name, "src");
      }
      load() {}
    },
  );
  const tick = () => {
    assert.equal(frames.size, 1);
    const [callback] = frames;
    frames.delete(callback);
    callback();
  };
  const sound = new LiveSound();
  t.after(() => sound.close());
  return { sound, clock, sources, players, frames, tick };
}

test("pause resumes from audible speech, mute advances drawing, stale ends cannot finish a step", async (t) => {
  const { sound, sources, clock, frames, tick } = setup(t);
  await sound.unlock();
  const ink = [];
  const done = sound.play(pcm, (fraction) => ink.push(fraction));
  const oldEnd = sources[0].onended;
  clock.currentTime = 1.3;
  clock.audible = 1.25;
  tick();
  sound.pause();
  assert.equal(sources[0].stopped, true);
  assert.equal(frames.size, 0);
  sound.setMuted(true);
  clock.audible = clock.currentTime = 5;
  sound.resume();
  sound.resume();
  oldEnd();
  assert.equal(sources.length, 2);
  assert.equal(sources[1].offset, 0.25);
  assert(!sources[1].connected);
  clock.audible = 5.25;
  tick();
  sound.setMuted(false);
  assert(sources[1].connected);
  sources[1].onended();
  await done;
  assert.deepEqual(ink, [0, 0.25, 0.25, 0.5, 1]);
  assert.equal(frames.size, 0);
});

test("speed changes preserve pitch, PCM bytes and elapsed position with one active player", async (t) => {
  const { sound, sources, clock, players, tick, frames } = setup(t);
  await sound.unlock();
  const ink = [];
  const done = sound.play(pcm, (fraction) => ink.push(fraction));
  clock.audible = 1.25;
  sound.setRate(1.5);
  const [media] = players;
  assert(sources[0].stopped);
  assert.equal(media.currentTime, 0.25);
  assert.equal(media.preservesPitch, true);
  assert.equal(media.playbackRate, 1.5);
  const wav = Buffer.from(await (await fetch(media.url)).arrayBuffer());
  assert.equal(wav.readUInt32LE(24), 24_000);
  assert.equal(wav.readUInt16LE(22), 1);
  assert.equal(wav.readUInt16LE(34), 16);
  assert.equal(wav.subarray(44).toString("base64"), pcm);
  media.currentTime = 0.6;
  tick();
  sound.setRate(2);
  sound.setMuted(true);
  assert.equal(media.playbackRate, 2);
  assert.equal(media.muted, true);
  sound.pause();
  assert.equal(frames.size, 0);
  assert(media.paused);
  sound.setRate(0.75);
  sound.resume();
  await Promise.resolve(); // an interrupted play() can reject after resume
  assert(!media.paused);
  assert.equal(media.playbackRate, 0.75);
  assert.equal(players.length, 1);
  media.currentTime = 0.8;
  tick();
  media.onended();
  await done;
  assert.deepEqual(ink, [0, 0.25, 0.6, 0.6, 0.8, 1]);
  assert.equal(frames.size, 0);
  await assert.rejects(fetch(media.url));
});

test("pause while waiting for speech, then cancel and close without leaking tutor settings", async (t) => {
  const { sound, players, sources, frames } = setup(t);
  await sound.unlock();
  sound.pause();
  sound.setMuted(true);
  sound.setRate(1.25);
  const ink = [];
  const held = sound.play(pcm, (fraction) => ink.push(fraction));
  assert.equal(players.length + sources.length + frames.size, 0);
  sound.resume();
  const [media] = players;
  const staleEnd = media.onended;
  assert.equal(media.muted, true);
  sound.stop();
  await held;
  staleEnd();
  assert.deepEqual(ink, [0]);
  assert(media.paused);
  await assert.rejects(fetch(media.url));
  sound.close();
  await sound.unlock();
  const next = sound.play(pcm, () => {});
  assert(sources[0].connected);
  sources[0].onended();
  await next;
});
