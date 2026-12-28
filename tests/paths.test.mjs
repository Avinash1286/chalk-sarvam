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

test("chapter mapping and lesson enqueue are atomic and cancellation detaches just that lesson", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { db, id, read, mark, claim, finish, remove } = await setup();
  const chapter = { id, index: 1 };
  const details = {
    topic: "Two quarters",
    language: "en-IN",
    voice: "aparna_en_edtech",
    pace: "normal",
    quality: "high",
    seconds: 30,
  };
  async function create(changes = {}) {
    const source = await db.run(async (ctx) => {
      const blob = new Blob(["chapter-input"]);
      const storageId = await ctx.storage.store(blob);
      const { sha256 } = await ctx.db.system.get("_storage", storageId);
      return { storageId, sha256, size: blob.size };
    });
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
  const movie = await create();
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
  for (const op of ["paths", "createPath", "path", "deletePath", "saveProgress"])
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
