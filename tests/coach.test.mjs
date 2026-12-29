import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";
const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: coach } = await runnerImport("./convex/coach.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  coach,
});
test("coach locks a turn once, isolates learners and invalidates reset sessions", async () => {
  const db = createTest(),
    a = internal.coach;
  const owner = "owner",
    key = "first",
    args = { owner, key, digest: "hash", reset: false };
  await db.mutation(a.begin, args);
  await assert.rejects(db.mutation(a.begin, { ...args, key: "parallel" }));
  await db.mutation(a.bind, { owner, key, session: "private" });
  await db.mutation(a.finish, {
    owner,
    key,
    success: true,
    message: "Goal",
    reply: "Study",
  });
  await assert.rejects(db.mutation(a.begin, args));
  assert.equal((await db.query(a.read, { owner })).history.length, 2);
  assert.equal((await db.query(a.read, { owner: "other" })).session, null);
  await db.mutation(a.begin, { ...args, key: "reset", reset: true });
  await db.mutation(a.finish, { owner, key: "reset", success: true });
  assert.deepEqual(await db.query(a.read, { owner }), {
    history: [],
    session: null,
    epoch: 1,
    pendingCleanup: false,
  });
});

test("temporary note sessions survive a failed cleanup without replacing normal chat", async () => {
  const db = createTest(),
    api = internal.coach,
    owner = "student";
  const first = { owner, key: "first" };
  await db.mutation(api.begin, { ...first, digest: "hash", reset: false });
  await db.mutation(api.bind, { ...first, session: "regular" });
  await db.mutation(api.bind, {
    ...first,
    session: "outline",
    temporary: true,
  });
  await db.mutation(api.finish, { ...first, success: true, cleaned: false });
  assert.equal((await db.query(api.read, { owner })).pendingCleanup, true);
  const second = { owner, key: "second" };
  const state = await db.mutation(api.begin, {
    ...second,
    digest: "hash2",
    reset: false,
  });
  assert.equal(state.temporary, "outline");
  assert.equal(state.session, "regular");
  await db.mutation(api.finish, { ...second, success: true, cleaned: true });
  const final = await db.query(api.read, { owner });
  assert.equal(final.pendingCleanup, false);
  assert.equal(final.session, "regular");
  assert.deepEqual(final.history, []);
});

test("taking over an expired turn preserves its receipt and rejects late completion", async () => {
  const db = createTest();
  const api = internal.coach;
  const owner = "learner";
  const args = { owner, key: "first", digest: "hash", reset: false };
  await db.mutation(api.begin, args);
  await db.mutation(api.bind, { owner, key: "first", session: "private" });
  await db.run(async ({ db }) => {
    const row = await db.query("coachSessions").unique();
    await db.patch(row._id, { busyUntil: Date.now() - 1 });
  });
  const next = await db.mutation(api.begin, { ...args, key: "second" });
  assert.equal(next.session, "private");
  const receipts = await db.run(({ db }) => db.query("coachUsage").collect());
  assert.equal(receipts.find((r) => r.key === "first").state, "interrupted");
  assert.equal(receipts.find((r) => r.key === "second").state, "pending");
  await assert.rejects(
    db.mutation(api.finish, { owner, key: "first", success: true }),
  );
  await db.mutation(api.finish, { owner, key: "second", success: true });
  await assert.rejects(db.mutation(api.begin, args));
});
