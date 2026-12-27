import test from "node:test";
import assert from "node:assert/strict";
import { echo } from "../src/studio/live/listen.ts";
test("reject likely acoustic feedback while allowing a fresh interruption", () => {
  assert.ok(echo("Calcium enters", "Calcium enters the cell."));
  assert.ok(echo("न्यूरॉन", "न्यूरॉन कैसे काम करते हैं?"));
  assert.equal(echo("Can we pause?", "Calcium enters the cell."), false);
  assert.equal(
    echo("What if calcium can't enter?", "Calcium enters the cell."),
    false,
  );
});
