import assert from "node:assert/strict";
import test from "node:test";
import { matchesRequest, streamOptions } from "../../scripts/stream-check.mjs";

const flags = ["--stream-benchmark", "--live"];
const env = {
  CHECK_ORIGIN: "http://127.0.0.1:8793",
  CHECK_TOPICS: JSON.stringify(["  How does a lever work?  "]),
  CHECK_PASSWORD: "unused",
  CHECK_RUN: "bench-one",
};

test("the local streaming probe requires explicit authorization and one local topic", () => {
  assert.equal(streamOptions([], env), null);
  assert.throws(() => streamOptions(["--stream-benchmark"], env));
  assert.throws(() => streamOptions([...flags, "extra"], env));
  for (const invalid of [
    { CHECK_ORIGIN: "https://remote.example" },
    { CHECK_ORIGIN: "http://127.0.0.1:8793@remote.example" },
    { CHECK_RUN: "../previous" },
    { CHECK_RUN: "" },
    { CHECK_PASSWORD: "" },
    { CHECK_TOPICS: "[]" },
    { CHECK_TOPICS: JSON.stringify(["one", "two"]) },
    { CHECK_TOPICS: JSON.stringify([" "]) },
  ])
    assert.throws(() => streamOptions(flags, { ...env, ...invalid }));
  assert.throws(
    () => streamOptions(flags, { ...env, CHECK_TOPICS: "hidden topic" }),
    (err) => !err.message.includes("hidden topic"),
  );
});

test("the probe rejects changes to the topic, language, model, lesson length and quality before spending", () => {
  const probe = streamOptions([...flags, "--screenshots"], {
    ...env,
    CHECK_USERNAME: "Student2",
  });
  assert.equal(probe.username, "Student2");
  assert.equal(probe.screenshots, true);
  assert.equal(JSON.stringify(probe).includes(env.CHECK_PASSWORD), false);
  const body = {
    topic: "How does a lever work?",
    model: "inkling-2-small",
    seconds: 60,
    quality: "high",
    pace: "normal",
    language: "en-IN",
  };
  assert.equal(matchesRequest(probe, body), true);
  for (const key of Object.keys(body)) {
    assert.equal(matchesRequest(probe, { ...body, [key]: "other" }), false);
  }
  assert.equal(
    matchesRequest(probe, { ...body, study: { mode: "teach" } }),
    false,
  );
});
