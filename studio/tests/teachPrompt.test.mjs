import test from "node:test";
import assert from "node:assert/strict";
import { teachPrompt } from "../src/studio/live/teachPrompt.ts";

const cue = {
  language: "en-IN",
  heading: "  First  layer\nfeature… ",
  title: "How does a classifier read a digit?",
  phrase: "The unit receives raw pixel brightnesses.",
  history: ["A handwritten eight has two loops."],
};

test("ask about the paused heading without exposing the narration", () => {
  assert.equal(
    teachPrompt(cue),
    "How would you explain “First layer feature” in your own words?",
  );
});

test("a heading or fallback title that already asks a question stands on its own", () => {
  assert.equal(
    teachPrompt({ ...cue, heading: "Why   two loops ??!" }),
    "Why two loops?",
  );
  assert.equal(teachPrompt({ ...cue, heading: "  " }), cue.title);
  assert.equal(
    teachPrompt({ ...cue, heading: "How does the first layer work" }),
    "How does the first layer work?",
  );
  assert.equal(
    teachPrompt({ ...cue, language: "hi-IN", heading: "यह कैसे होता है？" }),
    "यह कैसे होता है?",
  );
});

test("skip a placeholder title and avoid showing multiple questions", () => {
  const empty = { ...cue, title: "Saved lesson", heading: "… " };
  assert.equal(
    teachPrompt(empty),
    "How would you explain what’s happening here in your own words?",
  );
  assert.equal(teachPrompt({ ...cue, heading: "What? Why?" }), cue.title);
  assert.equal(
    teachPrompt({ ...cue, heading: "", title: "Gravity." }),
    "How would you explain “Gravity” in your own words?",
  );
});

test("each supported lesson language has a native question with and without a heading", () => {
  const samples = {
    "en-IN": ["Water", "explain"],
    "hi-IN": ["पानी", "कैसे"],
    "bn-IN": ["জল", "কীভাবে"],
    "mr-IN": ["पाणी", "कसा"],
    "ta-IN": ["நீர்", "எப்படி"],
    "te-IN": ["నీరు", "ఎలా"],
    "gu-IN": ["પાણી", "કેવી રીતે"],
    "kn-IN": ["ನೀರು", "ಹೇಗೆ"],
    "ml-IN": ["വെള്ളം", "എങ്ങനെ"],
    "pa-IN": ["ਪਾਣੀ", "ਕਿਵੇਂ"],
    "od-IN": ["ପାଣି", "କିପରି"],
  };
  for (const [language, [heading, word]] of Object.entries(samples)) {
    const prompt = teachPrompt({ ...cue, language, heading });
    assert.ok(prompt.includes(heading) && prompt.includes(word), language);
    assert.match(prompt, /^[^?]+\?$/u);
    const fallback = teachPrompt({ ...cue, language, heading: "", title: "" });
    assert.ok(fallback.includes(word), language);
    if (language !== "en-IN")
      assert.equal(teachPrompt({ ...cue, language, heading: "" }), fallback);
  }
});
