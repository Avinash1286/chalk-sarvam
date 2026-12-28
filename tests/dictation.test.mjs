import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: dictation } = await runnerImport("./convex/dictation.ts");
const { module: http } = await runnerImport("./convex/http.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  dictation,
  http,
});
const api = internal.dictation;
const clip = {
  owner: "first",
  key: "a".repeat(64),
  sha256: "b".repeat(64),
  audio: new ArrayBuffer(8044),
  language: "hi-IN",
};

function setup(t) {
  t.mock.timers.enable({ apis: ["Date"], now: 1_000_000 });
  const db = createTest({ transactionLimits: true });
  const clips = () =>
    db.query(
      async (ctx) => (await ctx.db.query("voiceClips").collect()).length,
    );
  const status = (id, owner = clip.owner) =>
    db.query(api.dictationStatus, { owner, id, now: Date.now() });
  const claim = () =>
    db.mutation(api.claimDictation, { lease: "worker-lease" });
  return { db, clips, status, claim };
}

for (const language of ["gu-IN", "kn-IN", "ml-IN", "pa-IN", "od-IN"]) {
  test("keep " + language + " intact on the worker claim", async (t) => {
    const { db, claim } = setup(t);
    await db.mutation(api.dictate, { ...clip, language });
    assert.equal((await claim()).language, language);
  });
}

test("only the gateway can submit clips and only a worker can claim their bytes", async (t) => {
  const { db, clips } = setup(t);
  const gateway = "g".repeat(40);
  const worker = "w".repeat(40);
  for (const [name, value] of [
    ["CHALK_GATEWAY_SECRET", gateway],
    ["CHALK_WORKER_SECRET", worker],
  ]) {
    const old = process.env[name];
    process.env[name] = value;
    t.after(() => {
      if (old === undefined) delete process.env[name];
      else process.env[name] = old;
    });
  }
  const post = (secret, op, body) =>
    db.fetch("/internal/" + op, {
      method: "POST",
      headers: {
        Authorization: "Bearer " + secret,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
    });
  const audio = Buffer.alloc(832044, 253).toString("base64");
  assert.equal((await post(worker, "dictate", { ...clip, audio })).status, 403);
  assert.equal((await post(gateway, "claimDictation", {})).status, 403);
  assert.equal((await post(worker, "dictationStatus", {})).status, 403);
  assert.equal((await post(gateway, "finishDictation", {})).status, 403);
  const submitted = await post(gateway, "dictate", { ...clip, audio });
  assert.equal(submitted.status, 200);
  const { id } = await submitted.json();
  assert.equal(await clips(), 1);
  const answer = await post(worker, "claimDictation", {
    lease: "caller-chosen",
  });
  assert.equal(answer.status, 200);
  const result = await answer.json();
  assert.equal(result.id, id);
  assert.notEqual(result.lease, "caller-chosen");
  assert.equal(result.audio, audio);
  assert.equal(await clips(), 0);
});

test("a question has one claim and an owner-scoped result that expires before cleanup", async (t) => {
  const { db, clips, claim, status } = setup(t);
  const { id } = await db.mutation(api.dictate, clip);
  assert.deepEqual(await db.mutation(api.dictate, clip), { id });
  await assert.rejects(
    db.mutation(api.dictate, { ...clip, language: "mr-IN" }),
    /409/,
  );
  await assert.rejects(
    db.mutation(api.dictate, { ...clip, sha256: "c".repeat(64) }),
    /409/,
  );
  assert.equal(await clips(), 1);
  await assert.rejects(status(id, "other"), /404/);
  assert.deepEqual(await status(id), { status: "queued" });
  const { lease } = await claim();
  assert.equal(await claim(), null);
  assert.equal(await clips(), 0);
  const reply = {
    id,
    lease,
    status: "complete",
    transcript: "आकाश नीला क्यों दिखता है?",
  };
  await assert.rejects(
    db.mutation(api.finishDictation, { ...reply, lease: "wrong" }),
    /409/,
  );
  await db.mutation(api.finishDictation, reply);
  assert.deepEqual(await status(id), {
    status: "complete",
    transcript: reply.transcript,
  });
  await assert.rejects(status(id, "other"), /404/);
  t.mock.timers.tick(60_001);
  assert.deepEqual(await status(id), { status: "expired" });
  await db.mutation(api.expire);
  const row = await db.query((ctx) => ctx.db.get("dictations", id));
  assert.equal(row.transcript, undefined);
  assert.deepEqual(await db.mutation(api.dictate, clip), { id });
  assert.equal(await claim(), null);
  const other = await db.mutation(api.dictate, { ...clip, owner: "other" });
  assert.notEqual(other.id, id);
  t.mock.timers.tick(24 * 60 * 60_000 + 1);
  await db.mutation(api.expire);
  await assert.rejects(status(id), /404/);
});

test("abandoned clips expire and a worker crash never requeues a paid claim", async (t) => {
  const { db, clips, claim, status } = setup(t);
  const running = await db.mutation(api.dictate, clip);
  const { lease } = await claim();
  const queued = await db.mutation(api.dictate, {
    ...clip,
    key: "c".repeat(64),
  });
  t.mock.timers.tick(6_001);
  assert.equal(await claim(), null);
  assert.deepEqual(await status(queued.id), { status: "expired" });
  await db.mutation(api.expire);
  assert.equal(await clips(), 0);
  assert.deepEqual(await status(running.id), { status: "running" });
  t.mock.timers.tick(17_001);
  await assert.rejects(
    db.mutation(api.finishDictation, { ...running, lease, status: "failed" }),
    /409/,
  );
  await db.mutation(api.expire);
  assert.deepEqual(await db.mutation(api.dictate, clip), running);
  assert.equal(await claim(), null);
});

test("an outage cannot trigger an unbounded sweep of abandoned recordings", async (t) => {
  const { db, clips, claim } = setup(t);
  for (let i = 0; i < 13; i++) {
    await db.mutation(api.dictate, {
      ...clip,
      key: i.toString(16).padStart(64, "0"),
    });
  }
  t.mock.timers.tick(7_000);
  await db.mutation(api.expire);
  assert.equal(await clips(), 1);
  assert.equal(await claim(), null);
  await db.mutation(api.expire);
  assert.equal(await clips(), 0);
});
