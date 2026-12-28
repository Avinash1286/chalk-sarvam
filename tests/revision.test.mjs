import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const load = async (module) => (await runnerImport("./convex/" + module + ".ts")).module;
const { internal, createTest } = defineTestApp({
  schema: (await load("schema")).default,
}).defineModules({
  revision: await load("revision"),
  jobs: await load("jobs"),
  documents: await load("documents"),
  storage: await load("storage"),
  http: await load("http"),
});

const owner = "me";
const other = "someone-else";
const key = "a".repeat(64);
const rev = internal.revision;

async function setup() {
  const db = createTest({ transactionLimits: true });
  const document = await db.run((ctx) =>
    ctx.db.insert("documents", { owner, title: "Private notes", pages: 1, digest: "hash" }),
  );
  const id = await db.run((ctx) =>
    ctx.db.insert("jobs", {
      kind: "generate",
      owner,
      key: "job",
      status: "complete",
      segments: [2, 2, 2],
      attempt: 1,
      ready: false,
      createdAt: Date.now(),
      updatedAt: Date.now(),
      details: {
        topic: "Private lesson",
        seconds: 30,
        pace: "normal",
        quality: "high",
        voice: "voice",
        study: { document, mode: "teach", concepts: ["c1", "c2"] },
      },
      totalSeconds: 6,
      sceneEnds: [2.017, 6],
      sourceIds: [["c1"], ["c2"]],
    }),
  );
  const list = async (user = owner) =>
    (await db.query(rev.list, { owner: user, cursor: null })).items;
  return {
    db,
    id,
    document,
    list,
    save: (event) => db.mutation(rev.record, { owner, id, key, ...event }),
    grade: (card, result, letter, by = owner) =>
      db.mutation(rev.review, {
        owner: by,
        id: card.id,
        attempts: card.attempts,
        key: letter.repeat(64),
        result,
      }),
    forget: (card, by = owner) => db.mutation(rev.forget, { owner: by, id: card.id }),
  };
}

test("a deck is repeatable, uses 25fps cuts and never reveals text or private keys", async () => {
  const { list, save, grade, forget, db, id } = await setup();
  await save({ kind: "scene" });
  await save({ kind: "scene" });
  const cards = await list();
  assert.deepEqual(
    cards.map((c) => [c.scene, c.atMs, c.attempts]),
    [
      [1, 2039, 0],
      [2, 5999, 0],
    ],
  );
  assert.doesNotMatch(JSON.stringify(cards), /Private|owner|document|_creationTime|key/);
  assert.deepEqual(await list(other), []);
  await assert.rejects(save({ kind: "scene", owner: other }), /404/);
  await assert.rejects(grade(cards[0], "known", "b", other), /404/);
  await assert.rejects(forget(cards[0], other), /404/);
  await forget(cards[0]);
  assert.equal((await list()).length, 1);
  await db.mutation(internal.jobs.cancel, { owner, id });
  assert.deepEqual(await list(), []);
  await assert.rejects(grade(cards[1], "known", "b"), /404/);
  await assert.rejects(save({ kind: "scene" }), /404/);
});

test("replays, concurrent tabs and early repeats do not advance intervals", async () => {
  const { save, list, grade, db } = await setup();
  const event = { kind: "teachback", atMs: 3700, result: "again" };
  await save(event);
  await save(event);
  const [missed] = await list();
  assert.deepEqual([missed.scene, missed.attempts, missed.step], [2, 1, 0]);
  assert.equal(missed.due - missed.updatedAt, 600_000);
  const first = await grade(missed, "known", "b");
  assert.equal(first.due, missed.due);
  assert.equal(first.step, 0);
  assert.deepEqual(await grade(missed, "known", "b"), first);
  await assert.rejects(grade(missed, "known", "c"), /409/);
  let current = first;
  for (const [i, days] of [1, 3, 7, 14, 30, 60, 60].entries()) {
    await db.run((ctx) => ctx.db.patch("revisionCards", current.id, { due: Date.now() - 10 }));
    current = await grade(current, "known", String(i + 1));
    assert.equal(current.due - current.updatedAt, days * 86_400_000);
  }
  assert.equal(current.known, 8);
  assert.equal(current.recent.length, 8);
  assert.equal(
    current.recent.every((x) => x.review && !("key" in x)),
    true,
  );
  const reset = await grade(current, "again", "d");
  assert.equal(reset.step, 0);
  assert.equal(reset.due - reset.updatedAt, 600_000);
});

test("bookmarks and visual attempts cannot reference unpublished moments", async () => {
  const { save, list, db, id } = await setup();
  await db.run((ctx) => ctx.db.patch("jobs", id, { status: "running", segments: [2] }));
  await assert.rejects(save({ kind: "scene" }), /409/);
  await assert.rejects(save({ kind: "doubt", atMs: 2000 }), /409/);
  await assert.rejects(save({ kind: "doubt", atMs: 1.5 }), /400/);
  await assert.rejects(save({ kind: "doubt", atMs: 1000, result: "known" }), /400/);
  await save({ kind: "doubt", atMs: 1111 });
  await save({ kind: "doubt", atMs: 1111 });
  await save({ kind: "doubt", atMs: 1717 });
  await save({ kind: "identify", atMs: 1750, result: "known" });
  await save({ kind: "identify", atMs: 1799, result: "again", key: "c".repeat(64) });
  const cards = await list();
  assert.deepEqual(
    cards.map((c) => [c.kind, c.atMs, c.attempts]),
    [
      ["doubt", 1111, 0],
      ["doubt", 1717, 0],
      ["identify", 1799, 2],
    ],
  );
});

test("a PDF card requires the cited concept and disappears with its source", async () => {
  const { save, list, db, document } = await setup();
  const event = { kind: "practice", atMs: 2040, result: "again", concept: "c2" };
  await assert.rejects(save({ ...event, concept: "c1" }), /400/);
  await save(event);
  await save({ kind: "doubt", atMs: 900 });
  assert.equal((await list()).length, 2);
  await db.mutation(internal.documents.deleteDocument, { owner, id: document });
  assert.deepEqual(
    (await list()).map((c) => c.kind),
    ["doubt"],
  );
  await assert.rejects(save(event), /404/);
});
