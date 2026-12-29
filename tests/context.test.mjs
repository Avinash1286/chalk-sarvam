import assert from "node:assert/strict";
import test from "node:test";
import { defineTestApp } from "convex-test";
import { runnerImport } from "vite";

const {
  module: { default: schema },
} = await runnerImport("./convex/schema.ts");
const { module: jobs } = await runnerImport("./convex/jobs.ts");
const { module: storage } = await runnerImport("./convex/storage.ts");
const { internal, createTest } = defineTestApp({ schema }).defineModules({
  jobs,
  storage,
});

async function setup() {
  const db = createTest({ transactionLimits: true });
  const owner = "learner";
  const lease = "active-worker";
  const id = await db.run((ctx) =>
    ctx.db.insert("jobs", {
      owner,
      lease,
      kind: "render",
      key: "test",
      status: "running",
      segments: [],
      ready: false,
      attempt: 1,
      expires: Date.now() + 45_000,
      createdAt: Date.now(),
      updatedAt: Date.now(),
    }),
  );
  await db.mutation(internal.jobs.start, {
    id,
    lease,
    title: "Orbit",
    totalSeconds: 9,
    sceneEnds: [2.017, 6, 9],
  });
  const file = (name) =>
    db.run(async (ctx) => {
      const data = new Blob([name]);
      const storageId = await ctx.storage.store(data);
      const { sha256 } = await ctx.db.system.get("_storage", storageId);
      return { storageId, size: data.size, sha256 };
    });
  return {
    admit: (user = owner) =>
      db.mutation(internal.jobs.admitTutor, {
        owner: user,
        id,
        digest: "b".repeat(64),
      }),
    finishTurn: (receipt) =>
      db.mutation(internal.jobs.finishTutor, {
        receipt,
        outcome: "complete",
        inputTokens: 12,
        outputTokens: 5,
      }),
    read: (atMs, user = owner) =>
      db.query(internal.jobs.context, { id, owner: user, atMs }),
    teach: (user = owner, atMs = 0) =>
      db.query(internal.jobs.context, { id, owner: user, atMs, teachBack: true }),
    send: async (index, cueMaps) =>
      db.mutation(internal.jobs.segment, {
        id,
        lease,
        index,
        duration: 3,
        file: await file(String(index)),
        cueMaps,
      }),
    finish: async () =>
      db.mutation(internal.jobs.finish, {
        id,
        lease,
        file: await file("movie"),
      }),
    cancel: () => db.mutation(internal.jobs.cancel, { id, owner }),
    status: () => db.query(internal.jobs.status, { id, owner }),
  };
}

const box = [0.2, 0.1, 0.5, 0.6];
const map = {
  scene: 2,
  language: "hi-IN",
  startMs: 2040,
  cues: [
    {
      startMs: 2200,
      endMs: 3400,
      words: [
        { atMs: 2200, text: "एक" },
        { atMs: 3100, text: "पत्थर" },
      ],
    },
    { startMs: 3510, endMs: 4500, words: [{ atMs: 3510, text: "गिरता" }] },
  ],
  regions: [
    {
      id: "s02:t001",
      kind: "text",
      title: true,
      text: "पृथ्वी",
      atMs: 2040,
      box,
    },
    { id: "s02:g001", kind: "graphic", atMs: 2800, cue: 0, box },
    { id: "s02:t002", kind: "text", text: "उत्तर", atMs: 3600, box },
  ],
};

test("active, owner-only context follows the published, frame-quantized timeline", async () => {
  const { read, send, status, cancel } = await setup();
  await assert.rejects(read(0), /409/);
  await assert.rejects(read(-1), /400/);
  await send(0, [map]);
  await assert.rejects(read(2500, "other"), /404/);
  await assert.rejects(read(3000), /409/);
  assert.equal((await read(2039)).scene, 1);
  assert.equal((await read(2040)).phrase, "");
  assert.deepEqual(await read(2799), {
    scene: 2,
    atMs: 2799,
    startMs: 2200,
    endMs: 3000,
    title: "Orbit",
    language: "hi-IN",
    phrase: "एक",
    history: [],
    heading: "पृथ्वी",
    regions: [{ id: "s02:t001", kind: "text", label: "पृथ्वी", atMs: 2040, box }],
  });
  assert.deepEqual((await read(2800)).regions[1], {
    id: "s02:g001",
    kind: "graphic",
    label: "एक",
    atMs: 2800,
    box,
  });
  // A replacement publishing an identical segment cannot rewrite a visible map.
  await send(0, [{ ...map, cues: [] }]);
  await send(1);
  assert.equal((await read(3100)).phrase, "एक पत्थर");
  assert.deepEqual((await read(3510)).history, ["एक पत्थर"]);
  assert.equal((await read(3599)).regions.length, 2);
  assert.equal((await read(3600)).regions[2].label, "उत्तर");
  assert.equal(JSON.stringify(await status()).includes("पृथ्वी"), false);
  await cancel();
  await assert.rejects(read(3100), /404/);
});

test("crossing a cut carries only the last audible phrase, without old labels or future words", async () => {
  const { read, send } = await setup();
  await send(0, [{
    ...map, scene: 1, startMs: 0,
    cues: [{
      startMs: 20, endMs: 2040,
      words: [{ atMs: 20, text: "पहले" }, { atMs: 2041, text: "future" }],
    }],
  }, map]);
  const cut = await read(2040);
  assert.equal(cut.previousPhrase, "पहले");
  assert.equal((await read(2200)).previousPhrase, "पहले");
  assert.deepEqual(cut.history, []);
  assert.equal(cut.phrase, "");
  assert.deepEqual(cut.regions.map(r => r.label), ["पृथ्वी"]);
  await send(1);
  assert.equal("previousPhrase" in await read(3510), false);
  await send(2);
  const next = await read(6000);
  assert.equal(next.previousPhrase, "गिरता");
  assert.deepEqual(next.regions, []);
  await assert.rejects(read(6000, "other"), /404/);
});

test("only the owner can teach back a complete, ordered lesson", async () => {
  const { teach, read, send, finish, cancel } = await setup();
  await send(0, [{
    ...map, scene: 1, startMs: 0,
    cues: [{ startMs: 10, endMs: 750, words: [{ atMs: 10, text: "पहले" }] }],
  }, map]);
  await send(1);
  await send(2, [{
    ...map, scene: 3, startMs: 6000,
    cues: [{ startMs: 6100, endMs: 8400, words: [{ atMs: 6120, text: "अंत" }] }],
  }]);
  await assert.rejects(teach(), /409/);
  await finish();
  await assert.rejects(teach("other"), /404/);
  assert.deepEqual(await teach(), {
    scene: 1, atMs: 0, heading: "",
    title: "Orbit", language: "hi-IN",
    lines: [
      { scene: 1, atMs: 10, endMs: 750, text: "पहले" },
      { scene: 2, atMs: 2200, endMs: 3400, text: "एक पत्थर" },
      { scene: 2, atMs: 3510, endMs: 4500, text: "गिरता" },
      { scene: 3, atMs: 6100, endMs: 8400, text: "अंत" },
    ],
  });
  const focused = await teach("learner", 2500);
  assert.equal(focused.scene, 2);
  assert.equal(focused.atMs, 2500);
  assert.equal(focused.heading, "पृथ्वी");
  assert.equal(focused.lines.length, 4);
  assert.equal("lines" in (await read(0)), false);
  await cancel();
  await assert.rejects(teach(), /404/);
});

test("completed legacy lesson keeps the scene and title without invented cues", async () => {
  const { read, send, finish, teach } = await setup();
  for (let i = 0; i < 3; i++) await send(i);
  await finish();
  await assert.rejects(teach(), /409/);
  assert.equal((await read(6000)).scene, 3);
  assert.deepEqual(await read(9000), {
    scene: 3,
    atMs: 9000,
    startMs: 9000,
    endMs: 9000,
    title: "Orbit",
    language: "en-IN",
    phrase: "",
    history: [],
    heading: "",
    regions: [],
  });
  await assert.rejects(read(9001), /409/);
});

test("one admission per tutoring turn across workers and network retries", async () => {
  const { admit, finishTurn, send } = await setup();
  await assert.rejects(admit());
  await send(0);
  await assert.rejects(admit("other"));
  const results = await Promise.allSettled([admit(), admit()]);
  const good = results.filter((r) => r.status === "fulfilled");
  assert.equal(good.length, 1);
  await finishTurn(good[0].value);
  await assert.rejects(finishTurn(good[0].value));
  await assert.rejects(admit());
});
