import test from "node:test";
import assert from "node:assert/strict";
import { clock, hold } from "../src/studio/live/moment.ts";
test("preserve the exact pause point and speed across a replay", () => {
  const v = {
    currentTime: 66.245678,
    playbackRate: 1.5,
    controls: true,
    readyState: 4,
    pause() {
      this.paused = true;
    },
  };
  const mark = hold(v, 85);
  assert.equal(clock(mark.time), "1:06");
  assert.equal(mark.atMs, 66245);
  assert.ok(v.paused && !v.controls);
  v.currentTime = 61;
  v.playbackRate = 1;
  mark.restore();
  assert.equal(v.currentTime, 66.245678);
  assert.equal(v.playbackRate, 1.5);
  assert.equal(v.controls, false);
  mark.release();
  assert.ok(v.controls && v.paused);
});
test("do not ask for an unpublished frame at the HLS edge", () => {
  const v = {
    currentTime: 12,
    playbackRate: 1,
    controls: true,
    readyState: 4,
    pause() {},
  };
  assert.equal(hold(v, 12).atMs, 11999);
  assert.equal(hold(v, 0).atMs, 0);
});
