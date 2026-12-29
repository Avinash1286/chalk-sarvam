import assert from "node:assert/strict";
import test from "node:test";
import {
  isVideoCommand,
  makeTurnGate,
} from "../src/studio/live/draw/turnGate.ts";
import { listen } from "../src/studio/live/listen.ts";

function conversation() {
  let now = 0;
  const events = [];
  const view = {
    partial: "",
    busy: true,
    onQuestion: (q) => events.push(q),
    onCommand: (action) => events.push("command " + action),
    onNotice: (message) => events.push("notice " + message),
    onInterrupt: () => events.push("cut"),
  };
  const gate = makeTurnGate(
    () => view,
    (value) => {
      view.partial = value;
    },
    () => events.push("voice off"),
    () => now,
  );
  return {
    ...gate,
    view,
    events,
    advance: (ms) => {
      now += ms;
    },
  };
}

test("one interruption and one question across interim revisions and duplicated finals", () => {
  const { setSpeaking, receive, view, events, advance } = conversation();
  setSpeaking("This is the water cycle.");
  for (const text of [
    "uh",
    "[noise]",
    "the water cycle",
    "this is the water cycle",
    "what",
  ]) {
    receive(text, false, "1");
  }
  assert.deepEqual(events, []);
  assert.equal(view.partial, "");
  receive("Wait", false, "1");
  receive("wait what", false, "1");
  receive("wait what happens", false, "1");
  assert.deepEqual(events, ["cut"]);
  assert.equal(view.partial, "wait what happens");
  receive("Wait, what happens?", true, "1");
  receive("wait what happens", true, "2");
  assert.equal(view.partial, "");
  assert.deepEqual(events, ["cut", "Wait, what happens?"]);
  advance(1000);
  view.busy = false;
  receive("Wait, what happens?", true, "3");
  assert.equal(events.length, 3);
});

test("the active caption and last 500ms reject speaker bleed but permit short follow-ups", () => {
  const { setSpeaking, receive, events, advance, view } = conversation();
  view.busy = false;
  setSpeaking("How does the current enter the cell?");
  receive("How does the current enter the cell now", true, "1");
  setSpeaking("Select option B. What happens on Earth?");
  receive("the current enter", true, "2");
  receive("Option B.", true, "3");
  receive("Earth?", true, "4");
  setSpeaking("");
  receive("What happens on Earth?", true, "5");
  advance(501);
  receive("What happens on Earth?", true, "6");
  assert.deepEqual(events, ["Option B.", "Earth?", "What happens on Earth?"]);
});

test("handle spoken controls locally only when the complete utterance matches", () => {
  const { setSpeaking, receive, events } = conversation();
  setSpeaking("Slow down. Stop listening.");
  receive("stop listening", false, "0");
  assert.deepEqual(events, []);
  for (const [i, text] of [
    "Why did it stop?",
    "Hey Chalk, please pause.",
    "Continue",
    "Repeat that",
    "Slow down",
    "Faster",
    "Stop listening",
  ].entries())
    receive(text, true, String(i));
  assert.deepEqual(events, [
    "cut",
    "Why did it stop?",
    "command pause",
    "command resume",
    "command replay",
    "command slower",
    "command faster",
    "voice off",
  ]);
});

test("a partial speed request never aborts the answer being adjusted", () => {
  const { setSpeaking, receive, events } = conversation();
  setSpeaking("Water vapor cools as the air rises.");
  for (const text of [
    "Hey Chalk",
    "Hey Chalk please",
    "Hey Chalk please slow",
    "Hey Chalk please slow d",
  ])
    receive(text, false, "1");
  receive("Hey Chalk, please slow down.", true, "1");
  assert.deepEqual(events, ["command slower"]);
});

test("return to a video only after a final transcript, closing capture and tutor first", () => {
  const { setSpeaking, receive, events, view } = conversation();
  view.onResumeVideo = () => events.push("video");
  setSpeaking("These dark pixels outline the ear.");
  for (const part of ["Continue", "continue the", "continue the video"]) {
    receive(part, false, "1");
    assert.deepEqual(events, []);
    assert.equal(view.partial, part);
  }
  receive("Continue the video!", true, "1");
  assert.equal(view.partial, "");
  assert.deepEqual(events, ["voice off", "cut", "video"]);
  receive("Continue the video!", true, "2");
  receive("What about my lesson?", true, "3");
  assert.equal(events.length, 3);
});

test("video commands require a target and cover each supported lesson language", () => {
  for (const phrase of [
    "Hey Chalk, please resume my lesson.",
    "Return to video",
    "Resume lesson",
    "Could you play the video please?",
    "वीडियो चलाओ।",
    "ভিডিওতে ফিরে যাও",
    "व्हिडिओ पुढे चालवा",
    "வீடியோவைத் தொடரவும்",
    "వీడియో కొనసాగించు",
    "વિડિયો ચાલુ રાખો",
    "ವಿಡಿಯೋ ಮುಂದುವರಿಸಿ",
    "വീഡിയോ തുടരൂ",
    "ਵੀਡੀਓ ਚਲਾਓ",
    "ଭିଡିଓ ଚଲାଅ",
  ]) {
    assert.equal(isVideoCommand(phrase), true, phrase);
  }
  for (const phrase of [
    "Continue",
    "Go back to the previous drawing",
    "What does resume the video mean?",
    "Can you play the video backwards?",
    "Continue the lesson about the cell membrane",
  ]) {
    assert.equal(isVideoCommand(phrase), false, phrase);
  }
});

test("the tutor's own words cannot switch views or submit a quiz", () => {
  const { receive, events, view, setSpeaking, advance } = conversation();
  view.onResumeVideo = () => events.push("video");
  setSpeaking("Say quiz me or resume the video.");
  receive("quiz me", true, "1");
  receive("resume the video", true, "2");
  setSpeaking("");
  receive("Resume the video", true, "3");
  assert.deepEqual(events, []);
  advance(501);
  receive("Continue", true, "4");
  receive("Continue", true, "5");
  receive("Quiz me!", true, "6");
  assert.deepEqual(events, ["command resume", "cut", "Quiz me!"]);
});

test("turning off the mic leaves the current drawing alone and ignores late words", () => {
  const { receive, events, view } = conversation();
  receive("Mute the mic", false, "1");
  assert.equal(view.partial, "Mute the mic");
  receive("mute the mic", true, "1");
  receive("echo", true, "2");
  assert.equal(view.partial, "");
  assert.deepEqual(events, ["voice off"]);
});

test("keep Indic marks in echo detection, commands and submitted questions", () => {
  const { setSpeaking, receive, events, view } = conversation();
  view.busy = false;
  setSpeaking("हवा में प्रकाश");
  receive("हवा में", true, "1");
  receive("हवा में प्रकाश कैसे चलता है?", true, "2");
  receive("धीरे बोलो।", true, "3");
  receive("மீண்டும் சொல்லுங்கள்", true, "4");
  receive("মাইক বন্ধ করো", true, "5");
  assert.deepEqual(events, [
    "हवा में प्रकाश कैसे चलता है?",
    "command slower",
    "command replay",
    "voice off",
  ]);
});

test("do not create a paid turn from a truncated long utterance", () => {
  const { receive, view, events } = conversation();
  view.busy = false;
  receive("words ".repeat(101), true, "1");
  assert.equal(events.length, 1);
  assert.match(events[0], /^notice /);
});

test("mic permission timeout closes the single Saaras session and ignores late readiness", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const permission = Promise.withResolvers();
  const start = t.mock.fn(() => permission.promise);
  const release = t.mock.fn();
  const onStop = t.mock.fn();
  const onReady = t.mock.fn();
  const onWords = t.mock.fn();
  const sockets = [];
  class Socket {
    constructor(url) {
      this.url = url;
      sockets.push(this);
    }
    close = t.mock.fn();
    receive(type) {
      return this.onmessage({
        data: JSON.stringify({ type, id: "1", text: "Late" }),
      });
    }
  }
  const original = globalThis.WebSocket;
  const location = Object.getOwnPropertyDescriptor(globalThis, "location");
  t.after(() => {
    globalThis.WebSocket = original;
    if (location) Object.defineProperty(globalThis, "location", location);
    else delete globalThis.location;
  });
  globalThis.location = new URL("http://127.0.0.1:8793");
  globalThis.WebSocket = Socket;
  listen(
    { listen: start, stopListening: release },
    "lesson",
    2345,
    "hi-IN",
    onWords,
    onStop,
    onReady,
  );
  const [ws] = sockets;
  assert.equal(ws.url.searchParams.get("language"), "hi-IN");
  assert.equal(ws.url.searchParams.get("atMs"), "2345");
  const pending = ws.receive("ready");
  await ws.receive("ready");
  await ws.receive("final");
  assert.equal(start.mock.callCount(), 1);
  t.mock.timers.tick(15_001);
  permission.resolve();
  await pending;
  await ws.receive("final");
  assert.equal(onReady.mock.callCount(), 0);
  assert.equal(onWords.mock.callCount(), 0);
  assert.equal(onStop.mock.callCount(), 1);
  assert.equal(release.mock.callCount(), 1);
  assert.equal(ws.close.mock.callCount(), 1);
  assert.equal(sockets.length, 1);
});
