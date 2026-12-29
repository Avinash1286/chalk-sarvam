import assert from "node:assert/strict";
import test from "node:test";
import { frameAt, reviewTarget } from "../src/studio/coachJump.ts";

const job = {
  id: "lesson",
  status: "ready",
  published_seconds: 4,
  sceneEnds: [4],
};
const jump = { job: "lesson", atMs: 3200, mode: "ask" };

test("only launch a coach review for the matching ready lesson and an available tutor", () => {
  assert.deepEqual(reviewTarget(jump, job, true), { atMs: 3200, mode: "ask" });
  assert.deepEqual(
    reviewTarget({ ...jump, atMs: 0, mode: "teach" }, job, true),
    { atMs: 0, mode: "teach" },
  );
  for (const change of [
    { job: "other" },
    { mode: undefined },
    { atMs: -1 },
    { atMs: 4000 },
    { atMs: 0.1 },
  ]) {
    assert.equal(reviewTarget({ ...jump, ...change }, job, true), null);
  }
  assert.equal(reviewTarget(jump, job, false), null);
  assert.equal(
    reviewTarget(jump, { ...job, status: "generating" }, true),
    null,
  );
  assert.equal(
    reviewTarget({ ...jump, mode: "teach" }, { ...job, sceneEnds: [] }, true),
    null,
  );
});

test("do not freeze a stale drawing during metadata load, seeking or active playback", () => {
  const frame = {
    paused: true,
    seeking: false,
    readyState: 2,
    HAVE_CURRENT_DATA: 2,
    currentTime: 1.001,
  };
  assert.ok(frameAt(frame, 1001));
  for (const change of [
    { paused: false },
    { seeking: true },
    { readyState: 1 },
    { currentTime: 1 },
  ]) {
    assert.equal(frameAt({ ...frame, ...change }, 1001), false);
  }
});
