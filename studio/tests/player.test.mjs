import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import {
  applyDetail,
  hasLocalOpening,
  nextDetailDelay,
  openingBuffered,
  openingBufferEvent,
  openingNetwork,
  waitForOpeningPair,
  observePublication,
  startSubmittedPlayback,
  alignOpeningFrame,
  preparePlayback,
} from "../src/studio/playback.ts";
test("opening polls account for request time without shortening retries", () => {
  assert.equal(nextDetailDelay(500, 230, true), 270);
  assert.equal(nextDetailDelay(500, 700, true), 0);
  assert.equal(nextDetailDelay(500, 230, false), 500);
  assert.equal(nextDetailDelay(1000, 700, true), 1000);
  assert.equal(nextDetailDelay(8000, 9000, true), 8000);
});
test("detail polls cannot revive a deleted item or replace newer progress", () => {
  const job = {
    id: "a",
    revision: 2,
    status: "generating",
    published_seconds: 6,
  };
  const jobs = [job, { id: "b" }];
  assert.equal(applyDetail(jobs, { ...job }), jobs);
  assert.equal(applyDetail(jobs, { ...job, revision: 1 }), jobs);
  assert.equal(applyDetail(jobs, { ...job, id: "deleted" }), jobs);
  const longer = { ...job, published_seconds: 9 };
  const updated = applyDetail(jobs, longer);
  assert.equal(updated[0], longer);
  assert.equal(updated[1], jobs[1]);
  assert.equal(jobs[0], job);
  assert.equal(applyDetail(updated, job), updated);
  const ready = { ...longer, status: "ready" };
  const complete = applyDetail(updated, ready);
  assert.equal(complete[0], ready);
  assert.equal(applyDetail(complete, longer), complete);
  assert.equal(applyDetail(updated, { ...ready, revision: 3 })[0].revision, 3);
});
test("a provisional prefix grows without changing the stream or rolling back a checkpoint", async (t) => {
  // The session channel is browser-only and would keep the Node test alive.
  const channel = new BroadcastChannel("test-session");
  t.after(() => channel.close());
  t.mock.method(globalThis, "BroadcastChannel", function () {
    return channel;
  });
  const { runnerImport } = await import("vite");
  const {
    module: { asVideo },
  } = await runnerImport("./studio/src/studio/api.ts");
  const row = {
    id: "lesson",
    status: "running",
    details: { seconds: 60 },
    createdAt: 1,
    updatedAt: 2,
    attempt: 1,
    provisional: true,
    streamPlayable: false,
    assetsReady: false,
    totalSeconds: 60,
    sceneEnds: [3.04],
    segments: [3],
  };
  const first = asVideo(row);
  assert.equal(first.preview_scene_count, 0);
  assert.equal(first.scene_count, 3);
  assert.ok(first.preview_url);
  assert.equal(first.preview_ready_to_play, false);
  assert.equal(waitForOpeningPair({ ...first, assets_ready: true }), false);
  const approved = asVideo({ ...row, streamPlayable: true });
  assert.equal(approved.preview_ready_to_play, true);
  assert.equal(approved.preview_url, first.preview_url);
  const replacement = applyDetail([first], approved);
  assert.equal(replacement[0], approved);
  assert.equal(applyDetail(replacement, first), replacement);
  const nextAttempt = asVideo({ ...row, attempt: 2 });
  assert.equal(applyDetail(replacement, nextAttempt)[0], nextAttempt);
  assert.equal(applyDetail([nextAttempt], approved)[0], nextAttempt);
  assert.equal(
    asVideo({ ...row, streamPlayable: true, segments: [] })
      .preview_ready_to_play,
    false,
  );
  assert.equal(
    asVideo({ ...row, streamPlayable: undefined }).preview_ready_to_play,
    true,
  );
  assert.equal(
    asVideo({ ...row, status: "complete" }).preview_ready_to_play,
    true,
  );
  const prefix = asVideo({ ...row, segments: [3, 0.04] });
  assert.equal(prefix.preview_scene_count, 1);
  const exact = asVideo({
    ...row,
    segments: [3, 0.04],
    provisional: false,
    assetsReady: true,
    totalSeconds: 63.36,
    sceneEnds: [3.04, 31.36, 63.36],
  });
  assert.equal(exact.preview_url, first.preview_url);
  assert.equal(exact.preview_scene_count, 1);
  const published = applyDetail([prefix], exact);
  assert.equal(published[0].total_seconds, 63.36);
  assert.equal(applyDetail(published, prefix), published);
});
const video = {
  readyState: 3,
  HAVE_FUTURE_DATA: 3,
  currentTime: 0,
  paused: true,
  buffered: { length: 1, start: () => 0.04, end: () => 12 },
};
const job = {
  attempt: 1,
  status: "generating",
  preview_url: "/preview",
  preview_ready_to_play: true,
  published_seconds: 12,
  total_seconds: 60,
};
const first = observePublication(null, { ...job, published_seconds: 3 }, 1000);
const buffered = (seconds) => ({
  ...video,
  duration: seconds,
  buffered: { ...video.buffered, end: () => seconds },
});

test("batch the first manifest only for a short, fresh, durable prefix", () => {
  const fresh = { ...job, assets_ready: true, published_seconds: 3 };
  assert.equal(waitForOpeningPair(fresh), true);
  for (const patch of [
    { attempt: 2 },
    { status: "queued" },
    { status: "ready" },
    { assets_ready: false },
    { published_seconds: 0 },
    { published_seconds: 5.98 },
    { total_seconds: 3 },
    { preview_url: null },
  ])
    assert.equal(waitForOpeningPair({ ...fresh, ...patch }), false);
});

test("only autostart when the opening has future data and a playable job", () => {
  for (const preview_ready_to_play of [undefined, false, true])
    assert.equal(
      openingBuffered(
        video,
        { ...job, preview_ready_to_play },
        false,
        first,
        6000,
      ),
      !!preview_ready_to_play,
    );
  const ready = { ...job, status: "ready", preview_url: null };
  assert.equal(
    openingBuffered({ ...video, readyState: 2 }, ready, false, first, 6000),
    false,
  );
  assert.equal(openingBuffered(buffered(2), ready, false, first, 6000), true);
  assert.equal(
    openingBuffered(video, { ...job, status: "failed" }, false, first, 6000),
    false,
  );
});
test("measure contiguous browser data, never the published count alone", () => {
  assert.equal(openingBuffered(buffered(3), job, false, first, 6000), false);
  assert.equal(openingBuffered(buffered(9.96), job, false, first, 6000), true);
  const hole = { length: 2, start: (i) => [0, 7][i], end: (i) => [3, 24][i] };
  assert.equal(
    openingBuffered({ ...video, buffered: hole }, job, false, first, 6000),
    false,
  );
  const native = { ...video, buffered: { length: 0 } };
  assert.equal(openingBuffered(native, job, false, first, 6000), false);
  assert.equal(openingBuffered(native, job, true, first, 6000), true);
  assert.equal(
    openingBuffered(
      native,
      { ...job, published_seconds: 6 },
      true,
      first,
      6000,
    ),
    false,
  );
});
test("a fast opening still needs two publication intervals and six buffered seconds", () => {
  const pair = { ...job, published_seconds: 6, assets_ready: true };
  const fast = { ...pair, published_seconds: 9 };
  const second = observePublication(first, pair, 2100);
  assert.equal(openingBuffered(buffered(6), pair, false, second, 2200), false);
  const update = observePublication(second, fast, 3000);
  assert.equal(openingBuffered(buffered(6), fast, false, update, 4120), true);
  assert.equal(
    openingBuffered(buffered(5.8), fast, false, update, 4120),
    false,
  );
  assert.equal(openingBuffered(buffered(6), fast, true, update, 4120), false);
  assert.equal(openingBuffered(buffered(6), fast, false, update, 6500), false);
  assert.equal(openingBuffered(buffered(6), fast, false, first, 3000), false);
  const partial = { ...fast, assets_ready: false };
  assert.equal(
    openingBuffered(buffered(6), partial, false, update, 4120),
    false,
  );
  assert.equal(applyDetail([partial], fast)[0], fast);
});

test("the first local buffer and server approval can arrive in either order", () => {
  const pending = { ...job, incremental: true, preview_ready_to_play: false };
  const approved = { ...pending, preview_ready_to_play: true };
  assert.equal(hasLocalOpening(buffered(6), 60), true);
  assert.equal(hasLocalOpening(buffered(4), 4), true);
  assert.equal(openingBuffered(buffered(6), pending, false, first), false);
  assert.equal(openingBuffered(buffered(3), approved, false, first), false);
  assert.equal(openingBuffered(buffered(6), approved, false, first), true);
  const complete = { ...approved, status: "ready", published_seconds: 60 };
  assert.equal(
    openingBuffered(buffered(3), complete, false, first, 0, 6),
    false,
  );
  assert.equal(
    openingBuffered(buffered(6), complete, false, first, 0, 6),
    true,
  );
});

test("slow link reserve uses actual fragment transfers and recovers after fast downloads", () => {
  const network = openingNetwork();
  network.sample(0, 3, 3400);
  network.sample(0, 3, 3400); // media recovery
  network.sample(1, 3, NaN);
  network.sample(1, 0, 3500);
  assert.equal(network.lead(60), 6);
  network.sample(1, 3, 3400);
  const approved = { ...job, incremental: true };
  const lead = network.lead(60);
  assert.ok(lead > 9 && lead < 12);
  assert.equal(network.lead(300), 18);
  assert.equal(
    openingBuffered(buffered(9), approved, false, first, 0, lead),
    false,
  );
  assert.equal(
    openingBuffered(buffered(12), approved, false, first, 0, lead),
    true,
  );
  network.sample(2, 3, 200);
  network.sample(3, 3, 140);
  network.sample(4, 3, 290);
  assert.equal(network.lead(60), 6);
});

test("opening marks are anonymous, one per submission and wake a single poll", () => {
  const element = Object.assign(new EventTarget(), {
    play: async () => {},
    pause() {},
  });
  const wake = test.mock.fn();
  element.addEventListener(openingBufferEvent, wake);
  globalThis.document = { createElement: () => element };
  try {
    const intent = preparePlayback("private-key");
    for (const phase of [
      "published",
      "manifest",
      "buffered",
      "ready",
      "play",
      "playing",
    ]) {
      intent.mark(phase);
      intent.mark(phase);
      const entries = performance.getEntriesByName(
        "chalk.stream." + phase,
        "mark",
      );
      assert.equal(entries.length, 1);
      assert.equal(entries[0].detail, null);
    }
    assert.equal(wake.mock.callCount(), 1);
    preparePlayback("next");
    assert.equal(
      performance
        .getEntriesByType("mark")
        .filter((m) => m.name.startsWith("chalk.stream.")).length,
      0,
    );
  } finally {
    delete globalThis.document;
  }
});

test("one quick pair cannot hide a slowdown or an unobserved burst", () => {
  const pair = { ...job, published_seconds: 6, assets_ready: true };
  const third = { ...pair, published_seconds: 9 };
  const second = observePublication(first, pair, 2140);
  const slow = observePublication(second, third, 5430);
  // 1.14 s then 3.29 s. The average looks healthy while the last interval
  // falls behind playback. A poll that skipped the pair is no stronger.
  assert.equal(openingBuffered(buffered(9), third, false, slow, 5500), false);
  const short = { ...third, total_seconds: 27 };
  assert.equal(openingBuffered(buffered(6), short, false, slow, 5500), false);
  assert.equal(openingBuffered(buffered(9), short, false, slow, 5500), true);
  const jump = observePublication(first, third, 3000);
  assert.equal(openingBuffered(buffered(9), third, false, jump, 3100), false);
  assert.equal(observePublication(second, pair, 2600), second);
});

test("slow publication reserves more media until encoding catches up", () => {
  // Nine new media seconds took 11 seconds to produce. At this rate a
  // 12-second prefix is unsafe despite having more than ten seconds.
  assert.equal(openingBuffered(video, job, false, first, 12000), false);
  assert.equal(
    openingBuffered(
      video,
      { ...job, published_seconds: 18 },
      false,
      first,
      13000,
    ),
    true,
  );
  const short = { ...job, published_seconds: 8, total_seconds: 8 };
  assert.equal(openingBuffered(buffered(8), short, false, first, 10000), true);
});

test("preloaded scenes do not pay for the worker's forecast twice", () => {
  // Recorded publication and worker approval polls from two Chrome runs.
  // Assume the prefix has been fetched by the time permission arrives.
  for (const [initial, start, seconds, published, approved] of [
    [6, 58769, 17.92, 60794, 77547],
    [12, 38949, 12.8, 39882, 52868],
  ]) {
    const prefix = { ...job, published_seconds: seconds };
    const pending = {
      ...prefix,
      incremental: true,
      preview_ready_to_play: false,
    };
    const batch = observePublication(
      null,
      { ...pending, published_seconds: initial },
      start,
    );
    const seen = observePublication(batch, pending, published);
    const media = buffered(seconds);
    assert.equal(
      openingBuffered(media, pending, false, seen, published),
      false,
    );
    assert.equal(openingBuffered(media, prefix, false, seen, approved), false);
    assert.equal(
      openingBuffered(
        media,
        { ...prefix, incremental: true },
        false,
        seen,
        approved,
      ),
      true,
    );
  }
});

test("worker approval and a continuous six-second opening are both required", () => {
  const pending = {
    ...job,
    incremental: true,
    published_seconds: 17.28,
    preview_ready_to_play: false,
  };
  // In the delayed middle-scene case, even the entire first scene ran out.
  const batch = observePublication(null, pending, 30606);
  assert.equal(
    openingBuffered(buffered(17.28), pending, false, batch, 30606),
    false,
  );
  const approved = { ...pending, preview_ready_to_play: true };
  const canStart = (v, state = approved, native = false) =>
    openingBuffered(v, state, native, batch, 55016);
  assert.equal(canStart(buffered(6)), true);
  assert.equal(canStart(buffered(6), approved, true), true);
  assert.equal(canStart(buffered(5.8)), false);
  assert.equal(canStart({ ...video, readyState: 2 }), false);
  assert.equal(canStart({ ...video, buffered: { length: 0 } }), false);
  const hole = { length: 2, start: (i) => [0, 4][i], end: (i) => [3, 16][i] };
  assert.equal(canStart({ ...video, buffered: hole }), false);
  assert.equal(canStart(video, { ...approved, published_seconds: 3 }), false);
  assert.equal(canStart(video, { ...pending, attempt: 2 }), false);
  assert.equal(canStart(video, { ...approved, attempt: 2 }), true);
  assert.equal(
    canStart(buffered(4), {
      ...approved,
      total_seconds: 4,
      published_seconds: 4,
    }),
    true,
  );
});

test("the private watch page preloads, waits for approval and checks actual media", async () => {
  const source = readFileSync(
    new URL("../../chalk/player/player.js", import.meta.url),
    "utf8",
  );
  const lesson = Object.assign(new EventTarget(), buffered(3), {
    canPlayType: () => "probably",
    play: test.mock.fn(async () => {}),
  });
  const elements = new Map([["lesson", lesson]]);
  const document = {
    getElementById(id) {
      if (!elements.has(id))
        elements.set(id, Object.assign(new EventTarget(), { dataset: {} }));
      return elements.get(id);
    },
  };
  let poll;
  let now = 38949;
  const row = {
    status: "running",
    segments: [3, 3, 3, 3],
    totalSeconds: 30,
    streamPlayable: false,
  };
  await runInNewContext(source, {
    document,
    location: { pathname: "/watch/example" },
    window: {},
    AbortController,
    fetch: async () => ({ ok: true, json: async () => ({ ...row }) }),
    performance: { now: () => now },
    setTimeout(fn, ms) {
      if (ms === 1000) poll = fn;
    },
    clearTimeout() {},
  });
  assert.equal(lesson.src, "/v1/jobs/example/index.m3u8");
  lesson.buffered = buffered(12).buffered;
  lesson.dispatchEvent(new Event("progress"));
  assert.equal(lesson.play.mock.callCount(), 0);
  row.segments.push(0.8);
  now = 52868;
  delete row.streamPlayable;
  await poll();
  assert.equal(lesson.play.mock.callCount(), 0);
  row.streamPlayable = true;
  lesson.buffered = buffered(3).buffered;
  await poll();
  assert.equal(lesson.play.mock.callCount(), 0);
  lesson.buffered = buffered(6).buffered;
  lesson.dispatchEvent(new Event("canplay"));
  assert.equal(lesson.play.mock.callCount(), 1);
});

test("resume holds a 12-second prefix until the new worker demonstrates progress", () => {
  const queued = { ...job, status: "queued" };
  const queuedAt = observePublication(first, queued, 1000);
  assert.equal(openingBuffered(video, queued, false, queuedAt, 2000), false);
  const resumed = { ...job, attempt: 2 };
  const prefix = observePublication(queuedAt, resumed, 3000);
  assert.equal(openingBuffered(video, resumed, false, prefix, 20000), false);
  const fresh = { ...resumed, published_seconds: 15 };
  const started = observePublication(prefix, fresh, 22000);
  assert.equal(
    openingBuffered(buffered(15), fresh, false, started, 22500),
    false,
  );
  const progress = { ...fresh, published_seconds: 18 };
  assert.equal(observePublication(started, progress, 24000), started);
  assert.equal(
    openingBuffered(buffered(18), progress, false, started, 24000),
    true,
  );
  assert.equal(
    openingBuffered(buffered(18), progress, false, started, 28000),
    false,
  );
  const replacement = { ...progress, attempt: 3 };
  const next = observePublication(started, replacement, 30000);
  assert.equal(
    openingBuffered(buffered(18), replacement, false, next, 31000),
    false,
  );
  assert.equal(
    openingBuffered(
      video,
      { ...resumed, status: "ready" },
      false,
      prefix,
      20000,
    ),
    true,
  );
});
test("one submitted element gets at most one autoplay across repeated events", () => {
  const element = { play: async () => {}, pause() {} };
  globalThis.document = { createElement: () => element };
  try {
    const intent = preparePlayback("initial");
    assert.equal(intent.key, "initial");
    assert.equal(intent.video, element);
    assert.equal(intent.claim(), true);
    assert.equal(intent.claim(), false);
    const resumed = preparePlayback("resume");
    assert.notEqual(resumed.key, intent.key);
    assert.equal(resumed.claim(), true);
  } finally {
    delete globalThis.document;
  }
});
test("AAC priming alignment", () => {
  const v = { ...video, seeking: false };
  assert.equal(alignOpeningFrame(v), true);
  assert.equal(v.currentTime, 0.04);
});
test("audible, muted, manual and abandoned start", async () => {
  for (const allowed of ["audible", "muted", "manual", undefined]) {
    const player = {
      muted: false,
      async play() {
        if (allowed === "audible" || (allowed === "muted" && this.muted))
          return;
        throw new DOMException("denied", "NotAllowedError");
      },
    };
    assert.equal(
      await startSubmittedPlayback(player, () => !!allowed),
      allowed,
    );
    assert.equal(player.muted, allowed === "muted");
  }
});
