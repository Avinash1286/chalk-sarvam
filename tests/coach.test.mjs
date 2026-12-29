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
  });
});
