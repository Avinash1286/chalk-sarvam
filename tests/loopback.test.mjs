import assert from "node:assert/strict";
import { join } from "node:path";
import test from "node:test";
import localOnly from "../scripts/convex-loopback.cjs";

const capture = localOnly((...args) => args);

test("both local backend builds listen on the workstation only", () => {
  const args = ["--port", "3290", "--site-proxy-port", "3291"];
  const options = { stdio: "ignore" };
  for (const suffix of ["", ".exe"]) {
    const path = join("dev", "convex-local-backend" + suffix);
    assert.deepEqual(capture(path, args, options), [
      path,
      ["--interface", "127.0.0.1", ...args],
      options,
    ]);
  }
  assert.equal(args.length, 4);
});

test("interface conflicts fail before launching and other programs are untouched", () => {
  for (const arg of ["-i", "--interface", "--interface=0.0.0.0"]) {
    assert.throws(() => capture("convex-local-backend", [arg]), /interface/);
  }
  const cmd = ["node", ["convex-local-backend", "--port", "3290"]];
  assert.deepEqual(capture(...cmd), cmd);
});
