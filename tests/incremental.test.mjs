import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: jobs } = await runnerImport("./convex/jobs.ts");
const { module: storage } = await runnerImport("./convex/storage.ts");
const { module: http } = await runnerImport("./convex/http.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  http,
  jobs,
  storage,
});

function cue(scene, startMs, endMs, word) {
  return {
    scene,
    startMs,
    endMs,
    language: "hi-IN",
    cues: [{ startMs, endMs, words: [{ atMs: startMs, text: word }] }],
    regions: [],
  };
}

async function setup({ study = false, render = false } = {}) {
  const db = createTest({ transactionLimits: true });
  const owner = "learner";
  const lease = "worker";
  const sourceIds = study ? [["c1"], ["c2"]] : undefined;
  const details = {
    topic: "Falling stones",
    voice: "guide",
    seconds: 30,
    language: "hi-IN",
    pace: "normal",
    quality: "high",
    ...(study
      ? { study: { document: "doc", mode: "teach", concepts: ["c1", "c2"] } }
      : {}),
  };
  const id = await db.run((ctx) =>
    ctx.db.insert("jobs", {
      owner,
      lease,
      kind: render ? "render" : "generate",
      key: "input",
      status: "running",
      segments: [],
      ready: false,
      attempt: 1,
      expires: Date.now() + 45_000,
      createdAt: Date.now(),
      updatedAt: Date.now(),
      ...(render ? {} : { details }),
    }),
  );
  const file = (name) =>
    db.run(async (ctx) => {
      const blob = new Blob([name]);
      const storageId = await ctx.storage.store(blob);
      const { sha256 } = await ctx.db.system.get("_storage", storageId);
      return { storageId, size: blob.size, sha256 };
    });
  const start = (changes = {}) =>
    db.mutation(internal.jobs.start, {
      id,
      lease,
      title: "Orbit",
      totalSeconds: 6,
      sceneEnds: [],
      incremental: true,
      ...(sourceIds ? { sourceIds } : {}),
      ...changes,
    });
  const send = async (index, duration, map, name = String(index)) =>
    db.mutation(internal.jobs.segment, {
      id,
      lease,
      index,
      duration,
      file: await file(name),
      ...(map ? { cueMaps: [map] } : {}),
    });
  return {
    id,
    owner,
    db,
    start,
    send,
    file,
    context: (atMs, teachBack = false) =>
      db.query(internal.jobs.context, {
        id,
        owner,
        atMs,
        ...(teachBack ? { teachBack } : {}),
      }),
    status: () => db.query(internal.jobs.status, { id, owner }),
    finish: async () =>
      db.mutation(internal.jobs.finish, {
        id,
        lease,
        file: await file("final"),
      }),
    cancel: () => db.mutation(internal.jobs.cancel, { id, owner }),
  };
}

test("live map clocks, fractional tails and note links survive a longer final lesson", async () => {
  const { start, send, status, context, file, finish } = await setup({
    study: true,
  });
  await start();
  assert.deepEqual((await status()).sourceIds, []);
  const first = cue(1, 0, 3840, "पहला");
  const second = cue(2, 3840, 7040, "दूसरा");
  await send(0, 3, first);
  await send(1, 0.84);
  await start(); // a lost acknowledgement must not reset the prefix
  const opening = await status();
  assert.equal(opening.provisional, true);
  assert.equal(opening.assetsReady, false);
  assert.deepEqual(opening.segments, [3, 0.84]);
  assert.deepEqual(opening.sceneEnds, [3.84]);
  assert.deepEqual(opening.sourceIds, [["c1"]]);
  assert.equal((await context(3839)).phrase, "पहला");
  await assert.rejects(context(3840), /409/);
  await send(2, 3, second); // published media can exceed its target
  assert.equal((await status()).totalSeconds, 7.04);
  assert.equal((await context(3840)).previousPhrase, "पहला");
  assert.equal((await context(3840)).phrase, "दूसरा");
  await assert.rejects(context(3840, true), /409/);
  await send(2, 3, { ...second, cues: [] });
  assert.equal((await context(3840)).phrase, "दूसरा");
  await assert.rejects(send(2, 3, second, "different"), /409/);
  await assert.rejects(
    start({ totalSeconds: 7.04, sceneEnds: [3.8, 7.04] }),
    /409/,
  );
  await assert.rejects(start({ totalSeconds: 3.84, sceneEnds: [3.84] }), /409/);
  await assert.rejects(finish(), /409/);
  const measured = {
    totalSeconds: 7.04,
    sceneEnds: [3.84, 7.04],
    checkpoint: await file("bundle"),
  };
  await start(measured);
  await start(measured);
  await assert.rejects(start(), /409/);
  const checked = await status();
  assert.equal(checked.provisional, undefined);
  assert.equal(checked.assetsReady, true);
  assert.deepEqual(checked.sourceIds, [["c1"], ["c2"]]);
  assert.deepEqual(checked.segments, [3, 0.84, 3]);
  await send(3, 0.2);
  await finish();
  assert.equal((await status()).status, "complete");
  assert.deepEqual(
    (await context(7040, true)).lines.map((c) => c.text),
    ["पहला", "दूसरा"],
  );
});

test("a durable checkpoint can overtake the encoder without changing the prefix", async () => {
  const { start, send, status, context, file, finish } = await setup();
  await start();
  await send(0, 3, cue(1, 0, 3200, "पहला"));
  const full = {
    totalSeconds: 5.12,
    sceneEnds: [3.2, 5.12],
    checkpoint: await file("bundle"),
  };
  await start(full);
  await assert.rejects(start({ ...full, incremental: false }), /409/);
  await assert.rejects(
    start({ ...full, sceneEnds: [3.2, 5.28], totalSeconds: 5.28 }),
    /409/,
  );
  await send(1, 0.2);
  await send(2, 1.92, cue(2, 3200, 5120, "दूसरा"));
  await finish();
  assert.equal((await status()).totalSeconds, 5.12);
  assert.equal((await context(3200)).phrase, "दूसरा");
});

test("reject inconsistent maps and stale appends before publishing", async () => {
  const { start, send, status, file, cancel } = await setup();
  await assert.rejects(start({ checkpoint: await file("early") }), /400/);
  await assert.rejects(start({ incremental: false }), /400/);
  await start();
  await assert.rejects(start({ lease: "previous" }), /409/);
  await assert.rejects(start({ totalSeconds: 7 }), /409/);
  await assert.rejects(send(0, 3), /409/);
  await assert.rejects(send(0, 3.04, cue(1, 0, 3840, "पहला")), /400/);
  await assert.rejects(send(0, 3, cue(2, 0, 3840, "दूसरा")), /409/);
  await assert.rejects(send(0, 3, cue(1, 40, 3840, "पहला")), /409/);
  await assert.rejects(send(0, 3, cue(1, 0, 2840, "पहला")), /409/);
  assert.deepEqual((await status()).segments, []);
  await send(0, 3, cue(1, 0, 3840, "पहला"));
  await assert.rejects(send(1, 3), /409/);
  await assert.rejects(send(1, 0.84, cue(2, 3000, 5120, "दूसरा")), /409/);
  await cancel();
  await assert.rejects(send(1, 0.84), /409/);
  const deleted = await status();
  assert.deepEqual(deleted.segments, []);
  assert.deepEqual(deleted.sceneEnds, []);
  assert.equal(deleted.provisional, undefined);
});

test("an exact replay cannot publish an MP4 one frame before the event ends", async () => {
  const { start, send, finish, status } = await setup({ render: true });
  await assert.rejects(start(), /400/);
  await start({ totalSeconds: 3.04, sceneEnds: [3.04] });
  await send(0, 3, cue(1, 0, 3040, "पहला"));
  await assert.rejects(finish(), /409/);
  await send(1, 0.04);
  assert.equal((await status()).streamPlayable, false);
  await finish();
  assert.equal((await status()).status, "complete");
  assert.equal((await status()).streamPlayable, true);
});

test("only the current worker can release a stream, even before the first segment", async (t) => {
  const { db, id, owner, start, send, file, status } = await setup();
  const gateway = "g".repeat(40);
  const worker = "w".repeat(40);
  for (const [name, token] of [
    ["CHALK_GATEWAY_SECRET", gateway],
    ["CHALK_WORKER_SECRET", worker],
  ]) {
    const original = process.env[name];
    process.env[name] = token;
    t.after(() => {
      if (original === undefined) delete process.env[name];
      else process.env[name] = original;
    });
  }
  const release = async (token, lease = "worker") =>
    (
      await db.fetch("/internal/playable", {
        method: "POST",
        headers: {
          Authorization: "Bearer " + token,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ id, lease }),
      })
    ).status;
  assert.equal(await release(worker), 409);
  await start();
  assert.equal((await status()).streamPlayable, false);
  assert.equal(await release("bad"), 401);
  assert.equal(await release(gateway), 403);
  assert.equal(await release(worker, "stale"), 409);
  assert.equal((await status()).streamPlayable, false);
  assert.equal(await release(worker), 200);
  const approved = await status();
  assert.equal(approved.streamPlayable, true);
  assert.deepEqual(approved.segments, []);
  assert.equal(await release(worker), 200);
  assert.deepEqual(await status(), approved);
  await send(0, 3, cue(1, 0, 3840, "पहला"));
  await start({ sceneEnds: [3.84, 6], checkpoint: await file("bundle") });
  assert.equal((await status()).streamPlayable, true);
  const library = await db.query(internal.jobs.library, {
    owner,
    cursor: null,
  });
  assert.equal(library.items[0].streamPlayable, true);

  // Reuse the published prefix but require a new forecast from its next encoder.
  t.mock.timers.enable({ apis: ["setTimeout"] });
  await db.mutation(internal.jobs.fail, {
    id,
    lease: "worker",
    error: "render_failed",
  });
  assert.equal((await status()).streamPlayable, false);
  await db.mutation(internal.jobs.resume, { id, owner, key: "try-again" });
  assert.equal((await status()).streamPlayable, false);
  await db.mutation(internal.jobs.wake, { id });
  await db.mutation(internal.jobs.claim, {
    lease: "new",
    worker: "new-worker",
  });
  assert.equal((await status()).streamPlayable, false);
  assert.equal(await release(worker), 409);
  assert.equal(await release(worker, "new"), 200);
  assert.equal((await status()).streamPlayable, true);
  assert.deepEqual((await status()).segments, [3]);
  await db.run((ctx) => ctx.db.patch("jobs", id, { expires: Date.now() - 1 }));
  assert.equal(await release(worker, "new"), 409);
  await db.mutation(internal.jobs.watch, { id, attempt: 2 });
  assert.equal((await status()).status, "queued");
  assert.equal((await status()).streamPlayable, false);
});

test("legacy precomputed streams have no forecast gate", async () => {
  const { db, id, start, status } = await setup();
  await start({ incremental: false, sceneEnds: [6] });
  assert.equal("streamPlayable" in (await status()), false);
  await assert.rejects(
    db.mutation(internal.jobs.playable, { id, lease: "worker" }),
    /409/,
  );
});

test("checkpoint recovery after repeated lease loss keeps its prefix and never claims a new plan", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { db, id, start, send, file, status, cancel } = await setup();
  const api = internal.jobs;
  const checkpoint = await file("saved-bundle");
  await start();
  await send(0, 3, cue(1, 0, 3840, "पहला"));
  await start({ sceneEnds: [3.84, 6], checkpoint });
  const row = () => db.run((ctx) => ctx.db.get("jobs", id));
  const patch = (fields) => db.run((ctx) => ctx.db.patch("jobs", id, fields));
  await patch({ attempt: 3, expires: 1 });
  await db.mutation(api.watch, { id, attempt: 3 });
  const backoff = await row();
  assert.equal(backoff.status, "queued");
  assert.equal(backoff.ready, false);
  assert.equal(backoff.due - backoff.updatedAt, 4000);
  await db.mutation(api.wake, { id });
  assert.equal(await db.mutation(api.claim, { worker: "early", lease: "other" }), null);
  await patch({ due: 1 });
  await db.mutation(api.recover);
  const claim = await db.mutation(api.claim, { worker: "new", lease: "fresh" });
  assert.equal(claim.attempt, 4);
  assert.equal(claim.checkpoint, true);
  assert.equal(claim.source.sha256, checkpoint.sha256);
  assert.deepEqual(claim.segments, [3]);
  await db.mutation(api.watch, { id, attempt: 3 });
  await assert.rejects(db.mutation(api.fail, { id, lease: "worker", error: "render_failed" }), /409/);
  assert.equal((await status()).status, "running");
  await assert.rejects(db.mutation(api.segment, {
    id, lease: "fresh", index: 0, duration: 3, file: await file("conflicting-prefix"),
  }), /409/);
  await patch({ expires: 1, attempt: 30 });
  await db.mutation(api.recover);
  const later = await row();
  assert.equal(later.due - later.updatedAt, 15 * 60_000);
  assert.deepEqual(later.segments, [3]);
  await cancel();
  await db.mutation(api.wake, { id });
  assert.equal(await db.mutation(api.claim, { worker: "late", lease: "late" }), null);
});

test("a lost render source never blocks the ready queue", async () => {
  const { db, id, status, file } = await setup({ render: true });
  const missing = await file("source");
  await db.run(async (ctx) => {
    await ctx.db.insert("files", { job: id, index: -2, data: missing });
    await ctx.storage.delete(missing.storageId);
    await ctx.db.patch("jobs", id, { expires: 1 });
  });
  await db.mutation(internal.jobs.recover);
  const result = await status();
  assert.equal(result.status, "failed");
  assert.equal(result.error, "source_invalid");
  assert.equal(result.canResume, false);
});
