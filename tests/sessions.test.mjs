import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: sessions } = await runnerImport("./convex/sessions.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  sessions,
});

test("expiry applies to reads immediately and maintenance is bounded", async (t) => {
  t.mock.timers.enable({ apis: ["Date"], now: 1_000_000 });
  const db = createTest({ transactionLimits: true });
  const identity = { owner: "one", name: "Learner" };
  const credential = { kind: "studio", digest: "f".repeat(64) };
  const read = () =>
    db.query(internal.sessions.session, { ...credential, now: Date.now() });
  const count = () =>
    db.query(async (ctx) => (await ctx.db.query("sessions").collect()).length);
  await db.mutation(internal.sessions.issueSession, {
    ...credential,
    ...identity,
  });
  for (let index = 0; index < 130; index++) {
    await db.mutation(internal.sessions.issueSession, {
      digest: index.toString(16).padStart(64, "0"),
      kind: "login",
    });
  }
  await db.mutation(internal.sessions.expire);
  assert.equal(await count(), 131);
  // Concurrent records get increasing creation times in the test backend.
  // Move beyond the last login expiry, keeping the studio boundary exact.
  t.mock.timers.tick(5 * 60_000 + 1000);
  await db.mutation(internal.sessions.expire);
  assert.equal(await count(), 3);
  await db.mutation(internal.sessions.expire);
  assert.equal(await count(), 1);
  t.mock.timers.tick((12 * 60 - 5) * 60_000 - 1001);
  assert.deepEqual(await read(), identity);
  t.mock.timers.tick(1);
  assert.equal(await read(), null);
  assert.equal(await count(), 1);
  await db.mutation(internal.sessions.expire);
  assert.equal(await count(), 0);
});
