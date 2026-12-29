import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: paths } = await runnerImport("./convex/paths.ts");
const { module: jobs } = await runnerImport("./convex/jobs.ts");
const { module: storage } = await runnerImport("./convex/storage.ts");
const { module: http } = await runnerImport("./convex/http.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  paths,
  jobs,
  storage,
  http,
});
const api = internal.paths;
const owner = "alice";
const input = { owner, goal: "Teach me fractions", level: "beginner", language: "en-IN", key: "a" };
const result = {
  title: "Fractions",
  chapters: [
    { title: "A quarter", objective: "Split a square into four equal parts." },
    { title: "Two quarters", objective: "Show two pieces make a half." },
    { title: "A garden", objective: "Find a quarter of a rectangle." },
  ],
};
const receipt = {
  status: "complete",
  request_sha256: "1".repeat(64),
  response_sha256: "2".repeat(64),
  elapsed_ms: 450,
  http_status: 200,
};

async function setup() {
  const db = createTest({ transactionLimits: true });
  const { id } = await db.mutation(api.createPath, input);
  const read = (user = owner) => db.query(api.path, { id, owner: user });
  const list = (user = owner) => db.query(api.paths, { owner: user, cursor: null });
  const mark = (index, completed, user = owner) =>
    db.mutation(api.saveProgress, { id, index, completed, owner: user });
  const claim = (lease = "lease") => db.mutation(api.claimPath, { lease });
  const finish = (changes = {}) =>
    db.mutation(api.finishPath, { id, lease: "lease", receipt, result, ...changes });
  const remove = (user = owner) => db.mutation(api.deletePath, { id, owner: user });
  return { db, id, read, list, mark, claim, finish, remove };
}

test("only the owner can inspect, update and delete the path, including on retries", async () => {
  const { db, id, read, list, mark, claim, finish, remove } = await setup();
  assert.deepEqual(await db.mutation(api.createPath, input), { id });
  for (const change of [{ goal: "different" }, { level: "advanced" }, { language: "mr-IN" }])
    await assert.rejects(db.mutation(api.createPath, { ...input, ...change }), /409/);
  assert.deepEqual(await list("bob"), { items: [], cursor: null });
  await assert.rejects(read("bob"), /404/);
  await assert.rejects(remove("bob"), /404/);
  assert.equal((await read()).status, "queued");
  await assert.rejects(mark(0, true), /409/);
  const task = await claim();
  assert.deepEqual(task, {
    id,
    goal: input.goal,
    level: input.level,
    language: input.language,
    lease: "lease",
  });
  assert.equal((await read()).status, "running");
  assert.equal((await read()).lease, undefined);
  assert.equal(await claim("race"), null);
  await assert.rejects(finish({ lease: "wrong" }), /409/);
  await assert.rejects(finish({ result: { ...result, chapters: [] } }), /400/);
  await finish();
  await assert.rejects(finish(), /409/);
  assert.equal((await read()).status, "ready");
  assert.equal((await read()).receipt, undefined);
  assert.deepEqual(await list(), { items: [await read()], cursor: null });
  await assert.rejects(mark(0, true, "bob"), /404/);
  for (const index of [-1, 0.5, 3]) await assert.rejects(mark(index, true), /404/);
  const first = await mark(1, true);
  assert.deepEqual(await mark(1, true), first);
  await mark(0, true);
  assert.deepEqual(
    (await read()).chapters.map((c) => c.completed),
    [true, true, false],
  );
  await mark(0, false);
  assert.deepEqual(
    (await list()).items[0].chapters.map((c) => c.completed),
    [false, true, false],
  );
  await remove();
  await assert.rejects(read(), /404/);
  await assert.rejects(db.mutation(api.createPath, input), /409/);
  assert.notEqual((await db.mutation(api.createPath, { ...input, owner: "bob" })).id, id);
});

test("an expired, failed or deleted paid request cannot be published or reissued", async () => {
  for (const mode of ["expired", "deleted", "failed"]) {
    const { db, id, claim, finish, read, remove } = await setup();
    await claim();
    if (mode === "expired") {
      await db.run((ctx) => ctx.db.patch("paths", id, { expires: 1 }));
      await assert.rejects(finish(), /409/);
      assert.equal(await db.mutation(api.expire), 1);
    } else if (mode === "deleted") await remove();
    else await finish({ result: undefined, receipt: undefined });
    if (mode !== "deleted") assert.equal((await read()).status, "failed");
    await assert.rejects(finish(), /409/);
    assert.equal(await claim("replacement"), null);
  }
});

const details = {
  topic: "Two quarters",
  language: "en-IN",
  voice: "aparna_en_edtech",
  pace: "normal",
  quality: "high",
  seconds: 30,
};

function upload(db, text = "chapter-input") {
  return db.run(async (ctx) => {
    const blob = new Blob([text]);
    const storageId = await ctx.storage.store(blob);
    const { sha256 } = await ctx.db.system.get("_storage", storageId);
    return { storageId, sha256, size: blob.size };
  });
}

test("a short video subject is preserved and a blank topic never queues", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const db = createTest({ transactionLimits: true });
  const source = await upload(db);
  const create = (topic) =>
    db.mutation(internal.jobs.create, {
      owner,
      key: "short-topic",
      source,
      kind: "generate",
      details: { ...details, topic },
    });
  await assert.rejects(create("  "), /400/);
  const { id } = await create("雨");
  const saved = await db.query(internal.jobs.status, { id, owner });
  assert.equal(saved.details.topic, "雨");
});

test("chapter mapping and lesson enqueue are atomic and cancellation detaches just that lesson", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { db, id, read, mark, claim, finish, remove } = await setup();
  const chapter = { id, index: 1 };
  async function create(changes = {}) {
    const source = await upload(db);
    return db.mutation(internal.jobs.create, {
      owner,
      key: "movie",
      kind: "generate",
      details,
      chapter,
      source,
      ...changes,
    });
  }
  await assert.rejects(create(), /409/);
  await claim();
  await finish();
  assert.equal((await db.query(internal.jobs.library, { owner, cursor: null })).items.length, 0);
  await assert.rejects(create({ owner: "bob" }), /404/);
  await assert.rejects(create({ chapter: { id, index: 3 } }), /404/);
  await assert.rejects(create({ kind: "render" }), /400/);
  await assert.rejects(create({ details: { ...details, language: "mr-IN" } }), /400/);
  await mark(0, true);
  await assert.rejects(create({ details: { ...details, model: "unknown" } }));
  const movie = await create();
  const saved = await db.query(internal.jobs.status, { id: movie.id, owner });
  assert.equal(saved.details.model, "sarvam-105b");
  assert.deepEqual(await create(), movie);
  await assert.rejects(create({ chapter: { id, index: 0 } }), /409/);
  await assert.rejects(create({ key: "another-tab" }), /409/);
  assert.deepEqual(
    (await read()).chapters.map((c) => c.jobId),
    [null, movie.id, null],
  );
  await db.mutation(internal.jobs.cancel, { owner, id: movie.id });
  assert.equal((await read()).chapters[1].jobId, null);
  assert.equal((await read()).chapters[0].completed, true);
  await assert.rejects(create(), /409/);
  const next = await create({ key: "new-lesson" });
  assert.notEqual(next.id, movie.id);
  await remove();
  await assert.rejects(create({ key: "late" }), /404/);
  assert.equal((await db.query(internal.jobs.status, { owner, id: next.id })).status, "queued");
  await db.mutation(internal.jobs.cancel, { owner, id: next.id });
});

const lessons = internal.jobs;
async function runningChapter() {
  const path = await setup();
  const { db } = path;
  await path.claim();
  await path.finish();
  const source = await upload(db);
  const chapter = { id: path.id, index: 1 };
  const request = {
    owner,
    key: "original",
    chapter,
    kind: "generate",
    source,
    details: { ...details, model: "inkling-2-small" },
  };
  const { id } = await db.mutation(lessons.create, request);
  const claimJob = async (id, lease) => {
    await db.mutation(lessons.wake, { id });
    return db.mutation(lessons.claim, { worker: "worker", lease });
  };
  const active = { id, lease: "original-lease" };
  assert.equal((await claimJob(id, active.lease)).id, id);
  const fail = (error = "plan_invalid") => db.mutation(lessons.fail, { ...active, error });
  const retry = (changes = {}) =>
    db.mutation(lessons.retryChapter, {
      owner,
      id,
      key: "retry",
      chapter,
      ...changes,
    });
  const status = (job) => db.query(lessons.status, { owner, id: job });
  return { ...path, request, active, claimJob, fail, retry, status };
}

test("a rejected chapter can be replaced once without changing its input or progress", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { db, read, list, mark, active, request, fail, retry, status, claimJob } =
    await runningChapter();
  const { id } = active;
  const { chapter, source } = request;
  assert.equal((await mark(1, true)).chapters[1].jobStatus, "running");
  await assert.rejects(retry({ verifiedPlanInvalid: true }), /409/);
  await fail();
  const part = (await list()).items[0].chapters[1];
  assert.equal(part.jobStatus, "failed");
  assert.equal(part.jobError, "plan_invalid");
  assert.equal(part.jobCanResume, undefined);
  await assert.rejects(retry({ owner: "bob" }), /404/);
  await assert.rejects(retry({ chapter: { ...chapter, index: 0 } }), /409/);
  await assert.rejects(retry({ key: " " }), /400/);
  await assert.rejects(retry({ key: request.key }), /409/);
  await assert.rejects(db.mutation(lessons.resume, { owner, id, key: "resume" }), /409/);

  const [next, repeated] = await Promise.all([retry(), retry()]);
  assert.deepEqual(repeated, next);
  assert.notEqual(next.id, id);
  assert.equal(next.status, "queued");
  assert.deepEqual((await read()).chapters[1], {
    ...part,
    jobId: next.id,
    jobStatus: "queued",
    jobError: null,
  });
  assert.equal((await read()).chapters[1].completed, true);
  assert.deepEqual((await status(next.id)).details, request.details);
  const failed = await status(id);
  assert.equal(failed.status, "failed");
  assert.equal(failed.error, "plan_invalid");
  assert.equal(failed.attempt, 1);
  assert.equal(failed.details, null);
  assert.equal(failed.supersededBy, undefined);
  const library = await db.query(lessons.library, { owner, cursor: null });
  assert.deepEqual(
    library.items.map((row) => row.id),
    [next.id],
  );
  await assert.rejects(retry({ key: "different" }), /409/);
  await assert.rejects(retry({ chapter: { ...chapter, index: 0 } }), /409/);
  await assert.rejects(db.mutation(lessons.create, request), /409/);
  await assert.rejects(db.mutation(lessons.heartbeat, active), /409/);
  await assert.rejects(fail(), /409/);
  await db.mutation(lessons.watch, { id, attempt: 1 });

  // A stale delete must not detach or purge the replacement's source.
  await db.mutation(lessons.cancel, { owner, id });
  await db.mutation(internal.storage.purge, { job: id });
  assert.equal((await read()).chapters[1].jobId, next.id);
  const task = await claimJob(next.id, "next");
  assert.equal(task.id, next.id);
  assert.equal(task.attempt, 1);
  assert.equal(task.source.sha256, source.sha256);
  assert.equal(task.source.size, source.size);
  assert.equal(await db.mutation(lessons.claim, { worker: "other", lease: "race" }), null);
  await db.mutation(lessons.cancel, { owner, id: next.id });
  await db.mutation(internal.storage.purge, { job: next.id });
  assert.equal(await db.run((ctx) => ctx.db.system.get("_storage", source.storageId)), null);
});

test("legacy planning failure needs proof, and competing keys cannot create two replacements", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { db, read, request, active, fail, retry, claimJob } = await runningChapter();
  await fail("generation_failed");
  await assert.rejects(retry(), /409/);
  const keys = ["first", "second"];
  const race = await Promise.allSettled(
    keys.map((key) => retry({ key, verifiedPlanInvalid: true })),
  );
  const won = race.findIndex((r) => r.status === "fulfilled");
  assert.notEqual(won, -1);
  assert.match(String(race[1 - won].reason), /409/);
  const next = race[won].value;
  assert.equal((await read()).chapters[1].jobId, next.id);
  await claimJob(next.id, "replacement");
  assert.deepEqual(await retry({ key: keys[won] }), {
    id: next.id,
    status: "running",
  });
  await assert.rejects(
    db.mutation(lessons.restore, {
      id: active.id,
      sourceSha256: request.source.sha256,
      title: "Saved",
      checkpoint: await upload(db, "checkpoint"),
    }),
    /409/,
  );
  await db.mutation(lessons.cancel, { owner, id: next.id });
  assert.equal((await read()).chapters[1].jobId, null);
  await assert.rejects(retry({ key: keys[won] }), /409/);
  await assert.rejects(retry({ key: "late", verifiedPlanInvalid: true }), /409/);
});

test("restoring a checkpoint fences paid retries and preserves the original resume", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { db, read, active, request, fail, retry, claimJob } = await runningChapter();
  const { id } = active;
  await fail("generation_failed");
  const checkpoint = await upload(db, "checkpoint");
  await db.mutation(lessons.restore, {
    id,
    sourceSha256: request.source.sha256,
    title: "Saved",
    checkpoint,
  });
  assert.equal((await read()).chapters[1].jobCanResume, true);
  await assert.rejects(retry({ verifiedPlanInvalid: true }), /409/);
  await db.mutation(lessons.resume, { owner, id, key: "resume" });
  const task = await claimJob(id, "restored");
  assert.equal(task.id, id);
  assert.equal(task.attempt, 2);
  assert.equal(task.checkpoint, true);
  assert.equal(task.source.sha256, checkpoint.sha256);
  assert.equal((await read()).chapters[1].jobId, id);
});

test("expiry, media, missing input, unrelated failures and deletion prevent paid retry", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  for (const mode of ["expired", "media", "missing", "storage_failed", "removed", "cancelled"]) {
    const { db, active, request, fail, retry, remove, status } = await runningChapter();
    const { id } = active;
    if (mode === "expired") {
      await db.run((ctx) => ctx.db.patch("jobs", id, { expires: 1 }));
      await db.mutation(lessons.watch, { id, attempt: 1 });
      await assert.rejects(fail(), /409/);
      assert.equal((await status(id)).leaseExpired, true);
    } else if (mode === "media") {
      await db.mutation(lessons.start, {
        ...active,
        totalSeconds: 1,
        sceneEnds: [1],
      });
      await db.mutation(lessons.segment, {
        ...active,
        index: 0,
        duration: 1,
        file: await upload(db, "segment"),
      });
      await assert.rejects(fail(), /409/);
      await fail("generation_failed");
    } else {
      await fail(mode === "storage_failed" ? mode : "plan_invalid");
      if (mode === "missing") await db.run((ctx) => ctx.storage.delete(request.source.storageId));
      if (mode === "removed") await remove();
      if (mode === "cancelled") await db.mutation(lessons.cancel, { owner, id });
    }
    await assert.rejects(retry({ verifiedPlanInvalid: true }), mode === "removed" ? /404/ : /409/);
    assert.equal((await db.run((ctx) => ctx.db.query("jobs").collect())).length, 1);
  }
});

test("only a worker can claim and settle, only the gateway can manage private paths", async (t) => {
  const { db, id } = await setup();
  const gateway = "g".repeat(40);
  const worker = "w".repeat(40);
  for (const [key, value] of [
    ["CHALK_GATEWAY_SECRET", gateway],
    ["CHALK_WORKER_SECRET", worker],
  ]) {
    const old = process.env[key];
    process.env[key] = value;
    t.after(() => {
      if (old === undefined) delete process.env[key];
      else process.env[key] = old;
    });
  }
  const post = (token, op, body = {}) =>
    db.fetch("/internal/" + op, {
      method: "POST",
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  for (const op of ["claimPath", "finishPath"]) assert.equal((await post(gateway, op)).status, 403);
  for (const op of ["paths", "createPath", "path", "deletePath", "saveProgress", "retryChapter"])
    assert.equal((await post(worker, op)).status, 403);
  assert.equal((await post("bad-token", "path", { id, owner })).status, 401);
  const claim = await (await post(worker, "claimPath", { lease: "forged" })).json();
  assert.equal(claim.id, id);
  assert.notEqual(claim.lease, "forged");
  assert.equal(
    (await post(worker, "finishPath", { id, lease: claim.lease, result, receipt })).status,
    200,
  );
  const row = await (await post(gateway, "path", { id, owner })).json();
  assert.equal(row.status, "ready");
  assert.equal(row.receipt, undefined);
});

test("placement hides keys, preserves the first answer and separates follow-up practice", async () => {
  const { db, id, read, claim, finish, list } = await setup();
  const diagnostic = {
    question: "Even shares?",
    choices: ["Equal area", "More corners", "More edges"],
    answer: 0,
    explanation: "The areas must match.",
  };
  const practice = { ...diagnostic, question: "Which tile can replace this one?" };
  await claim();
  await finish({
    result: { ...result, chapters: result.chapters.map((c) => ({ ...c, diagnostic, practice })) },
  });
  const check = (choice, kind = "diagnostic", index = 0, user = owner) =>
    db.mutation(api.answerCheck, { id, owner: user, kind, choice, index });
  const first = (await list()).items[0].chapters[0];
  assert.deepEqual(first.diagnostic, {
    question: diagnostic.question,
    choices: diagnostic.choices,
  });
  assert.equal(first.practice.answer, undefined);
  await assert.rejects(check(0, "diagnostic", 0, "bob"), /404/);
  for (const i of [1.2, 3, -2]) await assert.rejects(check(i), /400/);
  const before = await check(-1);
  assert.equal(before.chapters[0].diagnostic.correct, false);
  assert.equal(before.chapters[0].diagnostic.answer, 0);
  assert.equal(before.chapters[0].completed, false);
  assert.equal(before.chapters[0].practice.explanation, undefined);
  await assert.rejects(check(0), /409/);
  assert.deepEqual(await check(-1), before);
  const after = await check(0, "practice");
  assert.equal(after.chapters[0].practice.correct, true);
  assert.equal(after.chapters[0].diagnostic.correct, false);
  assert.deepEqual(await read(), after);
  await check(1, "practice", 1);
  await assert.rejects(check(0, "diagnostic", 1), /409/);
});
