import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: documents } = await runnerImport("./convex/documents.ts");
const { module: storage } = await runnerImport("./convex/storage.ts");
const { module: http } = await runnerImport("./convex/http.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  documents,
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
  for (const role of [worker, gateway])
    assert.equal((await post(role, "document", identity)).status, 200);
});
