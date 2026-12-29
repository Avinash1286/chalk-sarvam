import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const load = async (module) => (await runnerImport("./convex/" + module + ".ts")).module;
const { internal, createTest } = defineTestApp({
  schema: (await load("schema")).default,
}).defineModules({
  learning: await load("learning"),
  revision: await load("revision"),
  jobs: await load("jobs"),
  documents: await load("documents"),
  storage: await load("storage"),
  http: await load("http"),
});
const owner = "alice";
const other = "bob";
const goal = { goal: "Weather", dailyMinutes: 12, deadline: "2028-02-29", timezone: "Asia/Kathmandu" };
const empty = { profile: null, paths: [], lessons: [], concepts: [] };
const api = internal.learning;
const snapshot = (db, who = owner) => db.query(api.learningSnapshot, { owner: who });
const lesson = (db, changes = {}) =>
  db.run((ctx) =>
    ctx.db.insert("jobs", {
      owner,
      kind: "generate",
      key: "private-key",
      title: "Clouds",
      status: "complete",
      segments: [2, 2, 1.5],
      sceneEnds: [2, 5.5],
      ready: false,
      attempt: 1,
      createdAt: Date.now(),
      updatedAt: Date.now(),
      ...changes,
    }),
  );

test("model preferences are private, revisioned and survive saves by older clients", async () => {
  const db = createTest({ transactionLimits: true });
  const read = (who = owner) => db.query(internal.jobs.preferences, { owner: who });
  const base = { language: "en-IN", voice: "aparna_en_edtech", seconds: 60, pace: "normal", quality: "high" };
  const save = (revision, changes = {}) =>
    db.mutation(internal.jobs.savePreferences, { owner, ...base, revision, ...changes });
  assert.equal(await read(), null);
  assert.deepEqual(await save(0), { ...base, revision: 1 });
  assert.deepEqual(await read(), { ...base, revision: 1 });
  await save(1, { model: "qwen-3.8-27b" });
  await assert.rejects(save(1, { model: "qwen38-27b" }), /409/);
  const legacy = await save(2, { seconds: 90 });
  assert.deepEqual(legacy, { ...base, seconds: 90, model: "qwen-3.8-27b", revision: 3 });
  assert.deepEqual(await read(), legacy);
  await assert.rejects(save(3, { model: "unknown" }));
  await save(3, { model: "qwen38-27b" });
  assert.equal((await read()).model, "qwen38-27b");
  assert.equal(await read(other), null);
});

test("goal replacement clears omitted settings, forgetting is idempotent and scoped", async () => {
  const db = createTest({ transactionLimits: true });
  assert.deepEqual(await snapshot(db), empty);
  const save = (overrides) => db.mutation(api.saveLearningGoal, { owner, ...goal, ...overrides });
  assert.deepEqual(await save({ goal: " Weather " }), goal);
  assert.deepEqual(await snapshot(db, other), empty);
  assert.deepEqual((await snapshot(db)).profile, goal);
  for (const invalid of [
    { owner: " " }, { goal: " " }, { goal: "z".repeat(351) },
    { dailyMinutes: 0 }, { dailyMinutes: 1.5 }, { dailyMinutes: 1441 },
    { deadline: "2027-02-29" }, { deadline: "10/01" }, { timezone: "../UTC" },
  ]) await assert.rejects(save(invalid), /400/);
  const shorter = { goal: "Rain", dailyMinutes: 5 };
  await db.mutation(api.saveLearningGoal, { owner, ...shorter });
  await save({ owner: other });
  assert.deepEqual((await snapshot(db)).profile, shorter);
  for (let i = 0; i < 2; i++)
    assert.deepEqual(await db.mutation(api.forgetLearning, { owner }), { deleted: true });
  assert.deepEqual(await snapshot(db), empty);
  assert.deepEqual((await snapshot(db, other)).profile, goal);
});

test("path checks omit answer keys, distinguish skips, and reject foreign or unpublished media", async () => {
  const db = createTest({ transactionLimits: true });
  const mine = await lesson(db);
  const theirs = await lesson(db, { owner: other });
  const draft = await lesson(db, { status: "running" });
  const check = { question: "Secret", choices: ["a", "b"], answer: 0, explanation: "Secret" };
  const chapter = { title: "Rain", objective: "How drops form", completed: true, jobId: null };
  await db.run((ctx) =>
    ctx.db.insert("paths", {
      owner, goal: "Rain", title: "Water", status: "ready", language: "hi-IN", level: "beginner",
      createdAt: 0, updatedAt: 0,
      chapters: [
        { ...chapter, jobId: mine, diagnostic: { ...check, choice: 0 }, practice: check },
        { ...chapter, jobId: theirs, diagnostic: check, practice: { ...check, choice: 1 } },
        { ...chapter, jobId: draft, diagnostic: { ...check, choice: -1 }, practice: check },
        chapter,
      ],
    }),
  );
  const view = await snapshot(db);
  assert.equal(view.lessons.length, 1);
  assert.deepEqual(view.paths[0].chapters.map((c) => [c.jobId, c.diagnostic, c.practice]), [
    [mine, true, "pending"], [null, "skipped", false], [null, "skipped", "pending"], [null, null, null],
  ]);
  assert.equal(view.paths[0].chapters[0].seconds, 6);
  assert.equal((await snapshot(db, other)).paths.length, 0);
  assert.doesNotMatch(JSON.stringify(view), /owner|Secret|question|answer|choice|private-key|_creationTime/);
});

test("recent and old lessons use timed evidence, self-review never overwrites assessment", async () => {
  const db = createTest({ transactionLimits: true });
  const id = await lesson(db);
  const record = (kind, result, ch) => db.mutation(internal.revision.record, {
    owner, id, key: ch.repeat(64), kind, atMs: 2100, ...(result && { result }),
  });
  await record("teachback", "again", "a");
  await record("doubt", null, "b");
  await record("identify", "known", "c");
  const first = await snapshot(db);
  for (const card of first.concepts.filter((x) => x.kind !== "identify")) {
    await db.mutation(internal.revision.review, {
      owner, id: card.id, attempts: card.attempts, key: "d".repeat(64), result: "known",
    });
  }
  for (let i = 0; i < 25; ++i) await lesson(db, { key: String(i) });
  const current = await snapshot(db);
  assert.ok(current.lessons.some((item) => item.id === id));
  assert.equal(current.concepts.length, 3);
  assert.deepEqual((await snapshot(db, other)).concepts, []);
  const expected = {
    doubt: [null, "known", "unassessed"],
    teachback: ["again", "known", "needs_practice"],
    identify: ["known", null, "demonstrated"],
  };
  for (const card of current.concepts) {
    assert.deepEqual([card.job, card.scene, card.atMs], [id, 2, 2100]);
    assert.deepEqual([card.lastResult, card.selfReview, card.status], expected[card.kind]);
  }
  assert.doesNotMatch(JSON.stringify(current), /owner|private-key|recent|[abcd]{64}/);
  // A cancellation must hide lessons and evidence even before scheduled cleanup runs.
  await db.run((ctx) => ctx.db.patch("jobs", id, { status: "cancelled" }));
  assert.deepEqual((await snapshot(db)).concepts, []);
});

test("unverified PDF answers are not evidence of mastery and deleted notes are excluded", async () => {
  const db = createTest({ transactionLimits: true });
  const document = await db.run((ctx) => ctx.db.insert("documents", {
    owner, title: "Secret", pages: 1, digest: "private",
  }));
  const id = await lesson(db, {
    details: {
      topic: "Secret", seconds: 30, pace: "normal", quality: "high", voice: "v",
      study: { document, mode: "teach", concepts: ["c1"] },
    },
    sourceIds: [["c1"]],
  });
  await db.mutation(internal.revision.record, {
    owner, id, key: "e".repeat(64), kind: "practice", concept: "c1", result: "known", atMs: 100,
  });
  const view = await snapshot(db);
  assert.equal(view.concepts[0].status, "unassessed");
  assert.doesNotMatch(JSON.stringify(view), /Secret|document|private/);
  await db.run((ctx) => ctx.db.delete("documents", document));
  assert.deepEqual((await snapshot(db)).concepts, []);
});

test("only the authenticated gateway can read or change a learner profile", async (t) => {
  const db = createTest({ transactionLimits: true });
  const gateway = "g".repeat(40);
  const worker = "w".repeat(40);
  for (const [key, value] of [["CHALK_GATEWAY_SECRET", gateway], ["CHALK_WORKER_SECRET", worker]]) {
    const old = process.env[key];
    process.env[key] = value;
    t.after(() => {
      if (old === undefined) delete process.env[key];
      else process.env[key] = old;
    });
  }
  const post = (token, route, data = {}) => db.fetch("/internal/" + route, {
    method: "POST",
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: JSON.stringify({ owner, ...data }),
  });
  for (const route of ["saveLearningGoal", "learningSnapshot", "forgetLearning"]) {
    assert.equal((await post(worker, route)).status, 403);
    assert.equal((await post("wrong", route)).status, 401);
  }
  assert.equal((await post(gateway, "saveLearningGoal", goal)).status, 200);
  const response = await post(gateway, "learningSnapshot");
  assert.deepEqual((await response.json()).profile, goal);
  assert.equal(response.headers.get("cache-control"), "private, no-store");
  assert.equal((await post(gateway, "forgetLearning")).status, 200);
  assert.deepEqual(await snapshot(db), empty);
});
