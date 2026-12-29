import assert from "node:assert/strict";
import test from "node:test";
import {
  tutorAction,
  tutorCopy,
} from "../src/studio/live/draw/tutorCommands.ts";

test("board controls work by their visible names and spoken requests", () => {
  const examples = {
    quiz: [
      "Try a quiz",
      "Test me!",
      "Quiz me",
      "Return to quiz",
      "Back to the quiz",
      "Hey Chalk, could you please quiz me on this?",
    ],
    tap: ["Point it out"],
    connect: ["Connect the labels", "Match the labels, please."],
    edge: ["Find an edge"],
    teach: ["Teach back", "Let me explain it back"],
    back: [
      "Previous drawing",
      "Go back to previous drawing",
      "Show me the previous drawing.",
    ],
    forward: ["Next drawing", "Go to the next drawing."],
    lesson: ["Show lesson frame", "Please show me the lesson frame."],
    close: ["Close the quiz", "Back to the board"],
  };
  for (const [action, phrases] of Object.entries(examples)) {
    for (const phrase of phrases)
      assert.equal(tutorAction(phrase), action, phrase);
  }
});

test("preserves actual questions, activity answers and playback commands", () => {
  for (const text of [
    "How do I find an edge?",
    "Don't quiz me.",
    "Explain the previous drawing.",
    "Test me on a different topic.",
    "Why did you connect the labels?",
    "Can you teach me about edges?",
    "पिछला चित्र दिखाओ और इसे समझाओ",
    "Quiz me then show the next drawing",
    "Next",
    "Done",
    "Skip",
    "Resume video",
    "Continue",
    "A",
    "  ",
  ])
    assert.equal(tutorAction(text), undefined, text);
});

test("the board speaks each lesson language, including transcribed quiz requests", () => {
  const requests = {
    "en-IN": "Quiz me",
    "hi-IN": "क्विज़ शुरू करो।",
    "bn-IN": "আমাকে প্রশ্ন করো।",
    "mr-IN": "मला प्रश्न विचारा",
    "ta-IN": "என்னிடம் கேள்வி கேளுங்கள்",
    "te-IN": "నన్ను ప్రశ్న అడుగు",
    "gu-IN": "મને પ્રશ્ન પૂછો",
    "kn-IN": "ನನಗೆ ಪ್ರಶ್ನೆ ಕೇಳಿ",
    "ml-IN": "എന്നോട് ചോദ്യം ചോദിക്കൂ",
    "pa-IN": "ਮੈਨੂੰ ਸਵਾਲ ਪੁੱਛੋ",
    "od-IN": "ମୋତେ ପ୍ରଶ୍ନ ପଚାର",
  };
  const english = tutorCopy("en-IN");
  assert.deepEqual(english, {
    heading: "What would you like me to clarify?",
    hint: "Tap a detail, type a question, or ask by voice.",
    input: "Ask about the drawing…",
    practice: "Try it on the board",
  });
  for (const [locale, request] of Object.entries(requests)) {
    assert.equal(tutorAction(request.normalize("NFD")), "quiz", locale);
    const copy = tutorCopy(locale);
    for (const key of Object.keys(english)) {
      assert.ok(copy[key]?.trim(), locale + " " + key);
      if (locale !== "en-IN") assert.notEqual(copy[key], english[key]);
    }
  }
  assert.deepEqual(tutorCopy("or-IN"), tutorCopy("od-IN"));
  assert.deepEqual(tutorCopy("unknown"), english);
});
