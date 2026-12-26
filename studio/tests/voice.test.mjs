import test from "node:test";
import assert from "node:assert/strict";
import { wav, voiceLimit } from "../src/studio/voice.ts";

test("WAV samples clip to signed 16-bit PCM without wrapping", async () => {
  const audio = wav(Float32Array.of(-2, -1, -0.5, 0, 0.5, 1, 2));
  assert.equal(audio.type, "audio/wav");
  const view = new DataView(await audio.arrayBuffer());
  assert.deepEqual(
    Array.from({ length: 7 }, (_, index) =>
      view.getInt16(44 + 2 * index, true),
    ),
    [-32768, -32768, -16384, 0, 16384, 32767, 32767],
  );
});

test("the longest recording fits a 25-second 16 kHz mono upload", async () => {
  const audio = wav(new Float32Array(voiceLimit * 16000));
  assert.equal(audio.size, 800044);
  const view = new DataView(await audio.arrayBuffer());
  assert.equal(view.getUint32(28, true), 32000);
  assert.equal(view.getUint16(32, true), 2);
  assert.equal(view.getUint32(40, true), 800000);
});
