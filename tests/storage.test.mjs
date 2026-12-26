import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: storage } = await runnerImport("./convex/storage.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  storage,
});
const DAY = 24 * 60 * 60 * 1000;

function setup(t) {
  const before = process.env.CHALK_DEDICATED_STORAGE;
  delete process.env.CHALK_DEDICATED_STORAGE;
  t.after(() => {
    if (before === undefined) delete process.env.CHALK_DEDICATED_STORAGE;
    else process.env.CHALK_DEDICATED_STORAGE = before;
  });
  t.mock.timers.enable({ apis: ["Date"], now: 2 * DAY });
  const db = createTest({ transactionLimits: true });
  return {
    upload: () => db.run((ctx) => ctx.storage.store(new Blob(["board"]))),
    exists: (id) =>
      db.query(async (ctx) => !!(await ctx.db.system.get("_storage", id))),
    audit: () => db.query(internal.storage.audit),
    sweep: () => db.mutation(internal.storage.sweep),
    bind: (id) =>
      db.run(async (ctx) => {
        const job = await ctx.db.insert("jobs", {
          owner: "A",
          kind: "render",
          key: id,
          status: "queued",
          segments: [],
          ready: false,
          attempt: 0,
          createdAt: Date.now(),
          updatedAt: Date.now(),
        });
        await storage.publish(ctx, job, -2, {
          storageId: id,
          size: 5,
          sha256: (await ctx.db.system.get("_storage", id))?.sha256 ?? "",
        });
      }),
  };
}

test("abandoned uploads need explicit opt-in and strictly more than a day of grace", async (t) => {
  const { upload, exists, audit, sweep, bind } = setup(t);
  const file = await upload();
  t.mock.timers.tick(DAY);
  assert.equal((await audit()).scanned, 0);
  t.mock.timers.tick(1);
  assert.deepEqual(await sweep(), { enabled: false });
  assert.deepEqual(await audit(), {
    scanned: 1,
    abandoned: 1,
    bytes: 5,
    more: false,
  });
  assert.equal(await exists(file), true);
  process.env.CHALK_DEDICATED_STORAGE = "1";
  assert.equal((await sweep()).abandoned, 1);
  assert.equal(await exists(file), false);
  await assert.rejects(bind(file), /409/);
});

test("sweep checks bindings again after audit and leaves a fresh upload intact", async (t) => {
  const { upload, exists, audit, sweep, bind } = setup(t);
  const file = await upload();
  t.mock.timers.tick(DAY + 1);
  const fresh = await upload();
  assert.equal((await audit()).abandoned, 1);
  await bind(file);
  process.env.CHALK_DEDICATED_STORAGE = "1";
  assert.deepEqual(await sweep(), {
    enabled: true,
    scanned: 1,
    abandoned: 0,
    bytes: 0,
    more: false,
  });
  assert.equal((await sweep()).scanned, 0);
  assert.equal(await exists(file), true);
  assert.equal(await exists(fresh), true);
});

test("cursor survives deletions and closes its fixed window before advancing", async (t) => {
  const { upload, exists, sweep } = setup(t);
  const files = [];
  for (let i = 0; i < 66; ++i) files.push(await upload());
  // Convex assigns distinct fractional creation times within a clock tick.
  t.mock.timers.tick(DAY + 1000);
  const nextWindow = await upload();
  process.env.CHALK_DEDICATED_STORAGE = "1";
  assert.deepEqual(await sweep(), {
    enabled: true,
    scanned: 64,
    abandoned: 64,
    bytes: 320,
    more: true,
  });
  assert.equal(await exists(files[63]), false);
  assert.equal(await exists(files[64]), true);
  t.mock.timers.tick(DAY + 1000);
  assert.equal((await sweep()).abandoned, 2);
  assert.equal(await exists(files[65]), false);
  assert.equal(await exists(nextWindow), true);
  assert.equal((await sweep()).abandoned, 1);
  assert.equal(await exists(nextWindow), false);
});
