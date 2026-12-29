import test from "node:test";
import assert from "node:assert/strict";
import { explainIntent } from "../src/studio/live/draw/explainIntent.ts";

test("only a complete command submits a spoken explanation", () => {
  for (const phrase of [
    "I’m done.",
    "I'm done!",
    "I am done",
    "Check my answer",
    "Finish explaining",
    "हो गया।",
    "முடிந்தது",
    "হয়ে গেছে",
  ])
    assert.equal(explainIntent(phrase), "check", phrase);
  for (const phrase of [
    "The first layer receives pixels.",
    "When I'm done, the output is a score.",
    "I would check my answer by repeating the experiment.",
    "Could you show me another example?",
    "यह कैसे हो गया?",
  ])
    assert.equal(explainIntent(phrase), "answer", phrase);
});

test("learner can exit, revise or request a drawing instead of being assessed", () => {
  assert.equal(explainIntent("SKIP."), "close");
  assert.equal(explainIntent("Stop teach back"), "close");
  assert.equal(explainIntent("Try again!"), "restart");
  assert.equal(explainIntent("I'm stuck."), "explain");
  assert.equal(explainIntent("Show me"), "explain");
});
