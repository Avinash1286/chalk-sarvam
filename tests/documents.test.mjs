import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: documents } = await runnerImport("./convex/documents.ts");
const { module: jobs } = await runnerImport("./convex/jobs.ts");
const { module: storage } = await runnerImport("./convex/storage.ts");
const { module: http } = await runnerImport("./convex/http.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  documents,
  jobs,
  storage,
  http,
});
const api = internal.documents;

function setup() {
  const db = createTest({ transactionLimits: true });
  const file = (text) =>
    db.run(async (ctx) => {
      const blob = new Blob([text]);
      const storageId = await ctx.storage.store(blob);
      const { sha256 } = await ctx.db.system.get("_storage", storageId);
      return { storageId, size: blob.size, sha256 };
    });
  return {
    db,
    file,
    upload: async (owner = "alice", title = "Light") => ({
      owner,
      title,
      pages: 2,
      pdf: await file("notes:" + title),
      parsed: await file("parsed:" + title),
    }),
    put: (args) => db.mutation(api.putDocument, args),
    read: (id, owner = "alice") => db.query(api.document, { owner, id }),
    list: (owner = "alice") => db.query(api.documents, { owner }),
    remove: (id, owner = "alice") => db.mutation(api.deleteDocument, { owner, id }),
    exists: (ref) =>
      db.query(async (ctx) => !!(await ctx.db.system.get("_storage", ref.storageId))),
  };
}

test("replayed uploads preserve the original bytes through a storage sweep", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1_000_000 });
  const { db, put, exists, upload } = setup();
  const first = await upload();
  const extra = await upload();
  const result = await put(first);
  assert.deepEqual(await put(first), result);
  assert.deepEqual(await put({ ...extra, title: "Renamed" }), result);
  assert.deepEqual(await put(extra), result);
  assert.equal(await exists(extra.pdf), false);
  assert.equal(await exists(extra.parsed), false);
  t.mock.timers.tick(86_401_000);
  const sweep = await db.query(internal.storage.audit);
  assert.equal(sweep.scanned, 2);
  assert.equal(sweep.abandoned, 0);
});

test("only healthy claims survive, including long analyses, without requeueing lost work", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1_000_000 });
  const { db, put, upload, read } = setup();
  const { id } = await put(await upload());
  const request = { id, owner: "alice", language: "hi-IN" };
  const lease = { id, lease: "live" };
  await db.mutation(api.analyzeDocument, request);
  await db.mutation(api.claimDocument, { lease: "live" });
  for (let i = 0; i < 12; i++) {
    t.mock.timers.tick(15_000);
    assert.deepEqual(await db.mutation(api.heartbeatDocument, lease), { active: true });
    assert.equal(await db.mutation(api.expire), 0);
  }
  t.mock.timers.tick(120_000);
  await assert.rejects(db.mutation(api.heartbeatDocument, lease), /409/);
  await assert.rejects(db.mutation(api.finishDocument, lease), /409/);
  assert.equal(await db.mutation(api.expire), 1);
  assert.equal((await read(id)).status, "failed");
  assert.deepEqual(await db.mutation(api.analyzeDocument, request), { status: "failed" });
  assert.equal(await db.mutation(api.claimDocument, { lease: "next" }), null);
});

test("only ready private inputs create study jobs, with immutable scene sources across checkpoint recovery", async (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 1_000_000 });
  const { db, file, upload, put, remove } = setup();
  const owner = "alice";
  const { id: document } = await put(await upload());
  const study = { document, mode: "teach", concepts: ["c1", "c2"], first: 1, last: 2 };
  const details = {
    topic: "How light bends",
    model: "glm5.3-flash",
    voice: "shubh",
    quality: "high",
    pace: "normal",
    seconds: 30,
    study,
  };
  const task = { owner, kind: "generate", key: "first", details, source: await file("request") };
  const create = (change = {}) => db.mutation(internal.jobs.create, { ...task, ...change });
  await assert.rejects(create(), /409/);
  await db.mutation(api.analyzeDocument, { id: document, owner, language: "en-IN" });
  const { lease } = await db.mutation(api.claimDocument, { lease: "parse" });
  await db.mutation(api.finishDocument, { id: document, lease, analysis: await file("analysis") });
  await assert.rejects(create({ owner: "bob" }), /404/);
  await assert.rejects(create({ kind: "render" }), /400/);
  for (const patch of [
    { last: 3 },
    { first: 0 },
    { first: 2, last: 1 },
    { concepts: ["c1", "c1"] },
  ])
    await assert.rejects(create({ details: { ...details, study: { ...study, ...patch } } }), /400/);

  const { id } = await create();
  const status = () => db.query(internal.jobs.status, { owner, id });
  assert.equal((await status()).details.model, details.model);
  await assert.rejects(create({ details: { ...details, model: "sarvam-105b" } }), /409/);
  const claim = async (lease) => {
    await db.mutation(internal.jobs.wake, { id });
    return db.mutation(internal.jobs.claim, { worker: "worker", lease });
  };
  const args = { id, lease: "first" };
  assert.equal((await claim("first")).id, id);
  const start = (values = {}) =>
    db.mutation(internal.jobs.start, {
      ...args,
      totalSeconds: 12,
      sceneEnds: [6, 12],
      ...values,
    });
  assert.equal((await status()).sourceIds, undefined);
  for (const sourceIds of [[["c1"]], [["c1"], []], [["c1"], ["c3"]]])
    await assert.rejects(start({ sourceIds }), /400/);
  const sourceIds = [["c1"], ["c1", "c2"]];
  await start({ sourceIds, checkpoint: await file("bundle") });
  await start({ sourceIds });
  await assert.rejects(start({ sourceIds: [["c1"], ["c2"]] }), /409/);
  await db.mutation(internal.jobs.fail, { ...args, error: "render_failed" });
  await db.mutation(internal.jobs.resume, { id, owner, key: "resume" });
  assert.equal((await claim("second")).checkpoint, true);
  await start({ lease: "second" });
  const library = await db.query(internal.jobs.library, { owner, cursor: null });
  assert.deepEqual(library.items[0].details.study, study);
  assert.equal(library.items[0].details.model, details.model);
  assert.deepEqual(library.items[0].sourceIds, sourceIds);
  await assert.rejects(db.query(internal.jobs.status, { id, owner: "bob" }), /404/);

  await remove(document);
  assert.equal((await create()).id, id);
  await assert.rejects(create({ key: "new" }), /404/);
  await db.mutation(internal.jobs.cancel, { id, owner });
  const cancelled = await status();
  assert.equal(cancelled.details, null);
  assert.equal(cancelled.sourceIds, undefined);
  const deleted = await db.query((ctx) => ctx.db.get("jobs", id));
  assert.equal(deleted.sourceIds, undefined);
});

test("lesson history and retries preserve the exact Sarvam or Cerebras author", async (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 1_000_000 });
  const { db, file } = setup();
  const owner = "alice";
  const models = ["qwen38-27b", "qwen-3.8-27b", "inkling-2-small", "gpt-oss-120b"];
  for (const model of models) {
    const details = {
      topic: "A quarter",
      model,
      voice: "shubh",
      language: "hi-IN",
      quality: "high",
      pace: "normal",
      seconds: 60,
    };
    const source = await file(JSON.stringify(details));
    const job = { owner, kind: "generate", key: model, source, details };
    const { id } = await db.mutation(internal.jobs.create, job);
    assert.equal((await db.mutation(internal.jobs.create, job)).id, id);
    if (model === "qwen-3.8-27b") {
      await assert.rejects(
        db.mutation(internal.jobs.create, { ...job, details: { ...details, model: "qwen38-27b" } }),
        /409/,
      );
    }
    assert.equal((await db.query(internal.jobs.status, { owner, id })).details.model, model);
  }
  const { items } = await db.query(internal.jobs.library, { owner, cursor: null });
  assert.deepEqual(items.map((item) => item.details.model).sort(), models.sort());
});

test("ordinary jobs never gain study citations", async (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: 1_000_000 });
  const { db, file } = setup();
  const owner = "alice";
  const { id } = await db.mutation(internal.jobs.create, {
    owner,
    kind: "generate",
    key: "normal",
    source: await file("normal"),
  });
  await db.mutation(internal.jobs.wake, { id });
  const { lease } = await db.mutation(internal.jobs.claim, { worker: "worker", lease: "first" });
  await assert.rejects(
    db.mutation(internal.jobs.start, {
      id,
      lease,
      totalSeconds: 12,
      sceneEnds: [6, 12],
      sourceIds: [["c1"], ["c2"]],
    }),
    /400/,
  );
  assert.equal((await db.query(internal.jobs.status, { owner, id })).sourceIds, undefined);
});

test("stale document claim cleanup is bounded", async () => {
  const { db } = setup();
  await db.run(async (ctx) => {
    for (let n = 0; n < 65; n++)
      await ctx.db.insert("documents", {
        owner: "alice",
        title: "notes",
        pages: 2,
        digest: String(n),
        status: "running",
        expires: 1,
        language: "en-IN",
        lease: "worker",
      });
  });
  assert.equal(await db.mutation(api.expire), 64);
  assert.equal(await db.mutation(api.expire), 1);
});

test("analysis is exclusive, immutable, verified and erased with the PDF", async () => {
  const { db, file, put, upload, read, remove, exists } = setup();
  const source = await upload();
  const { id } = await put(source);
  assert.equal((await read(id)).status, "idle");
  const task = { id, owner: "alice", language: "ne-IN" };
  await assert.rejects(db.mutation(api.analyzeDocument, { ...task, owner: "bob" }), /404/);
  assert.deepEqual(await db.mutation(api.analyzeDocument, task), { status: "queued" });
  assert.deepEqual(await db.mutation(api.analyzeDocument, { ...task, language: "en-IN" }), {
    status: "queued",
  });
  const claimed = await Promise.all(
    ["first", "second"].map((lease) => db.mutation(api.claimDocument, { lease })),
  );
  assert.equal(claimed.filter(Boolean).length, 1);
  const { owner, language, lease, pdf, parsed } = claimed.find(Boolean);
  assert.equal(owner, task.owner);
  assert.equal(language, task.language);
  assert.equal(pdf.sha256, source.pdf.sha256);
  assert.equal(parsed.sha256, source.parsed.sha256);
  assert.deepEqual(await db.mutation(api.analyzeDocument, task), { status: "running" });
  const analysis = await file("concepts");
  const done = { id, lease, analysis };
  await assert.rejects(db.mutation(api.finishDocument, { ...done, lease: "wrong" }), /409/);
  await assert.rejects(db.mutation(api.finishDocument, { ...done, analysis: source.pdf }), /409/);
  await assert.rejects(
    db.mutation(api.finishDocument, { ...done, analysis: { ...analysis, size: 123 } }),
    /409/,
  );
  assert.deepEqual(await db.mutation(api.finishDocument, done), { status: "ready" });
  assert.equal((await read(id)).analysis.sha256, analysis.sha256);
  assert.deepEqual(await db.mutation(api.analyzeDocument, task), { status: "ready" });
  await assert.rejects(db.mutation(api.finishDocument, { id, lease }), /409/);
  assert.equal(await db.mutation(api.claimDocument, { lease: "third" }), null);
  await remove(id);
  assert.equal(await exists(analysis), false);
});

test("interrupted and deleted analyses cannot resume or publish", async () => {
  const { db, put, upload, remove } = setup();
  for (const title of ["failed", "deleted"]) {
    const { id } = await put(await upload("alice", title));
    const task = { id, owner: "alice", language: "hi-IN" };
    await db.mutation(api.analyzeDocument, task);
    const { lease } = await db.mutation(api.claimDocument, { lease: title });
    if (title === "deleted") await remove(id);
    else
      assert.deepEqual(await db.mutation(api.finishDocument, { id, lease }), { status: "failed" });
    await assert.rejects(db.mutation(api.heartbeatDocument, { id, lease }), /409/);
    await assert.rejects(db.mutation(api.finishDocument, { id, lease }), /409/);
    assert.equal(await db.mutation(api.claimDocument, { lease: "another" }), null);
  }
});

test("PDFs bind verified bytes atomically and deletion is owner-only", async () => {
  const { upload, put, read, list, remove, exists } = setup();
  const files = await upload();
  await assert.rejects(put({ ...files, parsed: { ...files.parsed, size: 2 } }), /409/);
  await assert.rejects(put({ ...files, pdf: { ...files.pdf, sha256: "wrong" } }), /409/);
  await assert.rejects(put({ ...files, parsed: files.pdf }), /409/);
  assert.deepEqual(await list(), []);
  const first = await put(files);
  const { id } = first;
  assert.deepEqual(Object.keys(first).sort(), ["createdAt", "id", "pages", "title"]);
  assert.equal(first.title, "Light");
  assert.equal(first.pages, 2);
  assert.ok(first.createdAt > 0);
  assert.deepEqual(await list("bob"), []);
  await assert.rejects(read(id, "bob"), /404/);
  await assert.rejects(remove(id, "bob"), /404/);
  await assert.rejects(put({ ...files, owner: "bob" }), /409/);
  const other = await put(await upload("bob"));
  assert.notEqual(id, other.id);
  const row = await read(id);
  assert.equal(row.title, first.title);
  for (const key of ["pdf", "parsed"]) {
    assert.equal(row[key].sha256, files[key].sha256);
    assert.equal(row[key].size, files[key].size);
    assert.ok(row[key].url);
  }
  const next = await put(await upload("alice", "Matter"));
  assert.deepEqual(await list(), [next, first]);
  assert.deepEqual(await remove(id), { deleted: true });
  assert.equal(await exists(files.pdf), false);
  assert.equal(await exists(files.parsed), false);
  await assert.rejects(read(id), /404/);
  assert.equal((await read(other.id, "bob")).title, "Light");
});

test("read through both authenticated roles but manage documents from the gateway only", async (t) => {
  const { db, upload } = setup();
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
  const post = (token, op, body) =>
    db.fetch("/internal/" + op, {
      method: "POST",
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  const args = await upload();
  assert.equal((await post(worker, "putDocument", args)).status, 403);
  const { id } = await (await post(gateway, "putDocument", args)).json();
  const identity = { owner: args.owner, id };
  assert.equal((await post(worker, "documents", { owner: args.owner })).status, 403);
  assert.equal((await post(worker, "deleteDocument", identity)).status, 403);
  assert.equal((await post("unknown", "document", identity)).status, 401);
  const task = { ...identity, language: "hi-IN" };
  assert.equal((await post(worker, "analyzeDocument", task)).status, 403);
  for (const op of ["claimDocument", "heartbeatDocument", "finishDocument"])
    assert.equal((await post(gateway, op, {})).status, 403);
  assert.deepEqual(await (await post(gateway, "analyzeDocument", task)).json(), {
    status: "queued",
  });
  const claim = await (await post(worker, "claimDocument", { lease: "forged" })).json();
  assert.equal(claim.id, id);
  assert.ok(claim.lease);
  assert.notEqual(claim.lease, "forged");
  for (const role of [worker, gateway])
    assert.equal((await post(role, "document", identity)).status, 200);
});
