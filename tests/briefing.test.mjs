import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";
const load = async (name) =>
  (await runnerImport("./convex/" + name + ".ts")).module;
const { internal, createTest } = defineTestApp({
  schema: (await load("schema")).default,
}).defineModules({
  briefing: await load("briefing"),
  revision: await load("revision"),
  jobs: await load("jobs"),
  documents: await load("documents"),
  storage: await load("storage"),
  http: await load("http"),
});
const api = internal.briefing;
const day = 86_400_000;
const owner = "learner";
const other = "another-learner";
const off = { enabled: false };

function setup(t, start = 0) {
  t.mock.timers.enable({
    apis: ["Date", "setTimeout"],
    now: Date.UTC(2026, 10, 1, 2, 15),
  });
  const db = createTest({ transactionLimits: true });
  const schedule = {
    owner,
    minute: 480,
    timezone: "Asia/Kathmandu",
    slots: Array.from({ length: 31 }, (_, i) => Date.now() + start + i * day),
  };
  const read = (who = owner) => db.query(api.read, { owner: who });
  const enable = (body = {}) =>
    db.mutation(api.enable, { ...schedule, ...body });
  const pause = (who = owner) => db.mutation(api.pause, { owner: who });
  const state = () => db.run((ctx) => ctx.db.query("dailyBriefings").collect());
  return { db, schedule, read, enable, pause, state };
}

async function lesson(db) {
  const id = await db.run((ctx) =>
    ctx.db.insert("jobs", {
      owner,
      kind: "generate",
      key: "private",
      title: "Clouds",
      status: "complete",
      segments: [2, 2, 2],
      sceneEnds: [2.017, 6],
      ready: false,
      attempt: 1,
      createdAt: 0,
      updatedAt: 0,
    }),
  );
  const save = (kind, data = {}) =>
    db.mutation(internal.revision.record, {
      id,
      owner,
      key: "a".repeat(64),
      kind,
      ...data,
    });
  return { id, save };
}

test("off by default, idempotent enable and pause, scoped to owner", async (t) => {
  const { db, read, enable, pause, state } = setup(t);
  assert.deepEqual(await read(), off);
  const { save } = await lesson(db);
  await save("scene");
  const published = await enable();
  assert.equal(published.enabled, true);
  assert.deepEqual(
    published.items.map((i) => i.atMs),
    [0, 2040],
  );
  assert.deepEqual(await read(other), off);
  assert.deepEqual(await pause(other), off);
  assert.deepEqual(await enable(), published);
  assert.equal((await state()).length, 1);
  const scheduled = (await state())[0].scheduled;
  assert.deepEqual(await pause(), off);
  assert.deepEqual(await pause(), off);
  assert.equal(
    (
      await db.run((ctx) =>
        ctx.db.system.get("_scheduled_functions", scheduled),
      )
    ).state.kind,
    "canceled",
  );
  assert.equal((await state()).length, 0);
  assert.equal(
    (await db.query(internal.revision.list, { owner, cursor: null })).items
      .length,
    2,
  );
});

test("re-read hides completed reviews, missing documents and cancelled lessons", async (t) => {
  const { db, enable, read } = setup(t);
  const { id, save } = await lesson(db);
  await save("doubt", { atMs: 1040 });
  await save("scene");
  const first = await enable();
  assert.equal(first.items.length, 3);
  const cards = await db.run((ctx) => ctx.db.query("revisionCards").collect());
  const document = await db.run((ctx) =>
    ctx.db.insert("documents", {
      owner,
      title: "Private",
      pages: 1,
      digest: "test",
    }),
  );
  await db.run((ctx) =>
    ctx.db.patch("revisionCards", cards[1]._id, { document }),
  );
  await db.mutation(internal.revision.review, {
    owner,
    id: cards[0]._id,
    attempts: 0,
    key: "b".repeat(64),
    result: "known",
  });
  assert.equal((await read()).items.length, 2);
  await db.run((ctx) => ctx.db.delete("documents", document));
  assert.equal((await read()).items.length, 1);
  await db.run((ctx) => ctx.db.patch("jobs", id, { status: "cancelled" }));
  assert.deepEqual((await read()).items, []);
});

test("weak cards come first, stale wakes skipped, missed days collapse, inactive plans expire", async (t) => {
  const { db, enable, read, state, schedule } = setup(t, 60_000);
  const { save } = await lesson(db);
  await save("scene");
  await save("teachback", { atMs: 2100, result: "again" });
  assert.equal((await enable()).preparedAt, null);
  t.mock.timers.setTime(schedule.slots[3]);
  const wake = (next) => db.mutation(api.wake, { owner, next });
  await wake(schedule.slots[0]);
  const result = await read();
  assert.equal(result.next, schedule.slots[4]);
  assert.equal(result.items[0].weak, true);
  assert.equal(result.items[0].atMs, 2100);
  await wake(schedule.slots[0]);
  assert.deepEqual(await read(), result);
  t.mock.timers.setTime(schedule.slots.at(-1));
  await wake(schedule.slots[4]);
  assert.deepEqual(await state(), []);
  assert.deepEqual(await read(), off);
});

test("bounds reject rapid or unbounded schedules and allow daylight-saving transitions", async (t) => {
  const { enable, schedule } = setup(t);
  for (const arg of [
    { minute: -1 },
    { minute: 1440 },
    { slots: [] },
    { slots: Array(31).fill(Date.now()) },
    { timezone: "../UTC" },
  ]) {
    await assert.rejects(enable(arg), /400/);
  }
  const slots = schedule.slots.map((x, i) => (i > 1 ? x + 3_600_000 : x));
  assert.equal(
    (await enable({ slots, timezone: "America/Chicago" })).until,
    slots.at(-1),
  );
});
