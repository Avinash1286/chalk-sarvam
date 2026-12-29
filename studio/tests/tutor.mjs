import assert from "node:assert/strict";
import { verifyHeldFrame } from "./visual.mjs";

// Sample only while the real AudioContext is producing non-silent samples.
// Counting colored ink on Excalidraw's static layer excludes the reference
// frame, white background, cursor and transparent interaction canvas.
function watchTutor() {
  const miniature = document.createElement("canvas");
  miniature.width = 320;
  miniature.height = 192;
  const ctx = miniature.getContext("2d", { willReadFrequently: true });
  const sizes = [];
  let captures = 0;
  const devices = navigator.mediaDevices;
  const capture = devices.getUserMedia;
  devices.getUserMedia = function (...args) {
    captures++;
    return capture.apply(this, args);
  };
  const source = AudioBufferSourceNode.prototype;
  const start = source.start;
  source.start = function (...args) {
    const analyser = this.context.createAnalyser();
    const signal = new Float32Array(analyser.fftSize);
    this.connect(analyser);
    const samples = [];
    sizes.push(samples);
    let frame;
    const sample = () => {
      frame = requestAnimationFrame(sample);
      analyser.getFloatTimeDomainData(signal);
      if (!signal.some((v) => Math.abs(v) > 0.001)) return;
      const canvas = document.querySelector(
        ".chalk-live-board canvas.excalidraw__canvas.static",
      );
      if (!canvas?.width || !canvas.height) return;
      ctx.clearRect(0, 0, 320, 192);
      ctx.drawImage(canvas, 0, 0, 320, 192);
      const data = ctx.getImageData(0, 0, 320, 192).data;
      let ink = 0;
      for (let i = 0; i < data.length; i += 4) {
        if (data[i + 3] > 40 && data[i + 2] > data[i] + 30) ink++;
      }
      if (ink > 0) samples.push(ink);
    };
    this.addEventListener("ended", () => cancelAnimationFrame(frame), {
      once: true,
    });
    start.apply(this, args);
    frame = requestAnimationFrame(sample);
  };
  return {
    activity: () => [captures, sizes.length],
    finish() {
      devices.getUserMedia = capture;
      source.start = start;
      return sizes;
    },
  };
}

// Offline Chrome only. Use a real user session, video, context, worklet, audio
// clock and canvas. Intercept both paid transports before visiting Studio.
export async function installTutorFixture(page, offlineCue = null) {
  const requests = [];
  const microphones = [];
  const pending = Promise.withResolvers();
  const finalVoice = Promise.withResolvers();
  const typedQuestion = "What does this arrow show?";
  const voiceQuestion = "तीर दाईं तरफ क्यों जाता है?";
  const voiceFollowup = "दूरी कैसे नापें?";
  const explanation = "The arrow points left.";
  const revised = "The arrow tip points right.";
  await page.routeWebSocket(/\/listen\?/, (socket) => {
    const params = new URL(socket.url()).searchParams;
    const text = [voiceQuestion, explanation, "option B"][microphones.length];
    assert.ok(text, "Unexpected microphone session");
    const send = (type, text, id = "1") =>
      socket.send(JSON.stringify({ type, text, id }));
    const mic = { params, frames: 0, closed: false, send };
    microphones.push(mic);
    socket.onMessage(async (data) => {
      // Exercise Chrome's real AudioWorklet with the supplied synthetic input.
      if (!Buffer.isBuffer(data) || data.length !== 3200) return;
      if (++mic.frames === 1) send("partial", text.slice(0, 5));
      if (mic.frames === 2) {
        if (text === voiceQuestion) await finalVoice.promise;
        send("final", text);
        send("final", text); // A repeated final must not trigger another turn.
      }
    });
    socket.onClose(() => {
      mic.closed = true;
    });
    send("ready");
  });

  // A soft test signal makes the audio clock observable without synthetic
  // silence accidentally passing a playback assertion.
  const tone = Buffer.alloc(24000 * 2);
  for (let i = 0; i < tone.length / 2; i++)
    tone.writeInt16LE(Math.round(128 * Math.sin((i * Math.PI) / 40)), i * 2);
  const pcm = tone.toString("base64");
  // Leave time to detect ink and click Stop before the first step ends,
  // even when Chrome is busy repainting after a viewport change.
  const firstStepPcm = Buffer.concat([tone, tone, tone]).toString("base64");
  await page.route("**/tutor", async (route) => {
    const data = route.request().postDataJSON();
    requests.push(data);
    const { question, intent, board } = data;
    if (question === "Unavailable follow-up")
      return route.fulfill({ status: 503, body: "" });
    if (question === "Cancel this turn") await pending.promise;
    const events = [];
    const target =
      board?.focus || board?.marks.find((item) => item.kind === "arrow")?.id;
    for (const i of question === typedQuestion ? [1, 2] : [1]) {
      const arrow = [100, 210 * i, 100 + 375 * i, 210 * i];
      const label = [100 + 188 * i, 210 * i - 70];
      const lesson = {
        heading: i === 1 ? "दिशा" : "दूरी",
        say:
          i === 1
            ? "तीर की नोक दाईं ओर है, इसलिए चलने की दिशा दाईं ओर है।"
            : "उसी पैमाने पर नीचे का तीर दोगुनी दूरी दिखाता है।",
      };
      events.push(
        {
          type: "step",
          audioPending: true,
          step:
            intent === "teach_back"
              ? {
                  ...lesson,
                  draw: [
                    { kind: "arrow", color: "blue", text: "", points: arrow },
                    {
                      kind: "text",
                      color: "ink",
                      text: i + " मीटर",
                      points: label,
                    },
                  ],
                }
              : {
                  ...lesson,
                  title: "दिशा और दूरी",
                  extend: Boolean(target),
                  targets: target ? [target] : [],
                  draw: target
                    ? [
                        ["line", "green", -160, 0, 160, 0],
                        ["text", 0, 60, "माप " + requests.length, "green"],
                      ]
                    : [
                        ["arrow", "blue", ...arrow],
                        ["text", ...label, i + " मीटर", "ink"],
                      ],
                },
        },
        {
          type: "audio",
          pcm: question === typedQuestion && i === 1 ? firstStepPcm : pcm,
        },
      );
    }
    const done = { type: "done" };
    if (intent === "teach_back") {
      done.feedback = {
        strength: "You identified the moving object.",
        misconception:
          question === revised ? "" : "The arrow points to the right.",
        omission: "",
        retry: "Which end leads the motion?",
        source: {
          scene: 1,
          atMs: 500,
          endMs: 1200,
          text: "The tip points right.",
        },
      };
    }
    return route.fulfill({
      contentType: "application/x-ndjson",
      body: [...events, done].map((v) => JSON.stringify(v) + "\n").join(""),
    });
  });

  const button = (name) =>
    page.getByRole("button", { name, exact: typeof name === "string" });
  const dialog = (name) => page.getByRole("dialog", { name, exact: true });
  const videoTab = page.getByRole("tab", { name: "Video", exact: true });
  const tutorTab = page.getByRole("tab", { name: "Live tutor", exact: true });
  const tutorPanel = page.getByRole("region", {
    name: "Live tutor",
    exact: true,
  });
  const download = page.getByRole("link", { name: "Download MP4" });
  const composer = page.getByRole("form", { name: "Lesson composer" });
  const video = page.locator("video");
  const stop = button("Stop answer");
  const close = button("Return to paused video");
  const tools = button("Board tools");
  async function chooseTool(name) {
    await tools.click();
    await tutorPanel
      .getByRole("group", { name: "Board actions" })
      .getByRole("button", { name, exact: true })
      .click();
  }
  async function checkRoom() {
    assert.equal(await tutorPanel.count(), 1);
    assert.equal(await videoTab.count(), 0);
    assert.equal(await tutorTab.count(), 0);
    assert.equal(await button("Open navigation").count(), 0);
    assert.equal(await button("New chat").count(), 0);
    assert.equal(await tutorPanel.locator("aside, .dl-side").count(), 0);
    assert.equal(await tutorPanel.getByRole("textbox").count(), 1);
    assert.ok(await tools.isVisible());
    assert.ok(await button("Start voice").isVisible());
    assert.ok(await button("Resume video at 0:02").isVisible());
    assert.ok(
      await page.locator(".dl-inline").evaluate((room) => {
        const bounds = room.getBoundingClientRect();
        return (
          bounds.width >= innerWidth - 2 && bounds.height >= innerHeight - 2
        );
      }),
    );
  }
  const finished = () => stop.waitFor({ state: "hidden" });
  function checkRequest(count, intent, region, spoken = true) {
    assert.equal(requests.length, count);
    const turn = requests.at(-1);
    assert.equal(turn.atMs, 2000);
    assert.equal(turn.intent, intent);
    assert.equal(turn.level, "auto");
    assert.equal(turn.language, "hi-IN");
    assert.equal(turn.spoken, spoken);
    assert.equal(turn.region, region);
    if (intent === "ask") {
      assert.equal(turn.canvas, true);
      assert.ok(["focused", "playful"].includes(turn.style));
      if (turn.board) {
        // The browser owns the full Excalidraw scene and paused video pixels.
        assert.deepEqual(Object.keys(turn.board).sort(), [
          "focus",
          "marks",
          "title",
        ]);
        const allowed = new Set([
          "id",
          "kind",
          "x",
          "y",
          "w",
          "h",
          "color",
          "direction",
          "text",
        ]);
        assert.ok(turn.board.marks.length > 0 && turn.board.marks.length <= 90);
        for (const mark of turn.board.marks)
          assert.ok(Object.keys(mark).every((key) => allowed.has(key)));
      }
    } else {
      assert.ok(!turn.canvas && !turn.board);
    }
  }
  function checkMic(count) {
    assert.equal(microphones.length, count);
    const mic = microphones.at(-1);
    assert.equal(mic.params.get("language"), "hi-IN");
    assert.equal(mic.params.get("atMs"), "2000");
    assert.ok(mic.frames >= 2 && mic.closed);
  }
  async function checkMobile(pane, screenshot, name) {
    const desktop = page.viewportSize();
    await page.setViewportSize({ width: 360, height: 740 });
    assert.ok(await pane.evaluate((d) => d.scrollWidth <= d.clientWidth + 1));
    if (pane === tutorPanel) await checkRoom();
    await screenshot(name + "-mobile");
    await page.setViewportSize(desktop);
  }

  async function continueFromBookmark({ tutor = false } = {}) {
    await button(tutor ? "Resume video at 0:02" : /^Continue from/).click();
    await page.waitForFunction(() => {
      const v = document.querySelector("video");
      return !v.paused && v.currentTime > 2.05 && v.controls;
    });
    if (!tutor) await video.evaluate((v) => v.pause());
    assert.equal(await video.evaluate((v) => v.playbackRate), 1.25);
  }

  async function ask(screenshot) {
    // Pause/review and visual practice must never request a tutor or microphone.
    assert.equal(requests.length, 0);
    assert.equal(microphones.length, 0);
    await video.evaluate((v) => {
      v.pause();
      v.currentTime = 2;
    });
    await page.waitForFunction(() => !document.querySelector("video").seeking);
    // Preserve the owner's context for full-stack checks. Isolated browser
    // tests can supply a synthetic cue without ever making a network call.
    await page.route(
      "**/context?atMs=2000",
      async (route) => {
        const cue = offlineCue
          ? structuredClone(offlineCue)
          : await (await route.fetch()).json();
        assert.equal(cue.atMs, 2000);
        assert.equal(cue.language, "hi-IN");
        assert.equal(cue.tutor, true);
        cue.regions = [
          {
            id: "s01:g001",
            kind: "graphic",
            label: "Blue arrow",
            box: [0.1, 0.2, 0.8, 0.4],
          },
          {
            id: "s01:t002",
            kind: "text",
            label: "Velocity",
            box: [0.12, 0.22, 0.21, 0.35],
          },
        ];
        return route.fulfill({ json: cue });
      },
      { times: 1 },
    );
    await page.emulateMedia({ reducedMotion: "no-preference" });
    const media = await page.evaluateHandle(watchTutor);
    const player = await video.elementHandle();
    const sidebar = page.locator("#studio-sidebar");
    await videoTab.waitFor();
    assert.equal(await videoTab.getAttribute("aria-selected"), "true");
    assert.ok(await download.isVisible());
    assert.ok(await composer.isVisible());
    assert.ok(await sidebar.isVisible());
    await screenshot("video-tab");
    await button("Ask Chalk").click();
    const pane = tutorPanel;
    const input = pane.getByLabel("Ask about this moment");
    const send = button("Send question");
    const idle = pane.locator(".drawing-wait");
    const board = pane.locator(".chalk-live-board[aria-label]");
    const canvas = board.locator("canvas.excalidraw__canvas.static");
    await idle.waitFor();
    await input.waitFor();
    await button("Start voice").waitFor();
    await checkRoom();
    assert.equal(await dialog("Ask Chalk").count(), 0);
    assert.ok(await sidebar.isHidden());
    assert.ok(await video.isHidden());
    assert.ok(await download.isHidden());
    assert.ok(await composer.isHidden());
    assert.ok(await pane.evaluate((p) => !!p.closest(".dl-inline")));
    assert.ok(await send.isDisabled());
    assert.equal(await pane.getByRole("combobox").count(), 0);
    assert.ok(
      await video.evaluate(
        (v) => v.paused && !v.controls && v.currentTime === 2,
      ),
    );
    // Verify the reference is the actual held frame without sending pixels over the wire.
    const reference = pane.getByRole("img", { name: "Paused lesson frame" });
    await verifyHeldFrame(reference);
    await screenshot("ask-chalk-ready");
    await checkMobile(pane, screenshot, "ask-chalk-ready");
    await input.fill("  ");
    assert.ok(await send.isDisabled());
    await input.fill(typedQuestion);
    assert.equal(requests.length, 0);
    assert.equal(microphones.length, 0);
    assert.deepEqual(await media.evaluate((probe) => probe.activity()), [0, 0]);
    assert.ok(await idle.isVisible());

    await input.press("Enter");
    await canvas.waitFor();
    await button("Ask about 2 मीटर").waitFor();
    await finished();
    checkRequest(1, "ask");
    assert.equal(requests[0].question, typedQuestion);
    assert.ok(!requests[0].board);
    assert.deepEqual(requests[0].previous, []);
    assert.deepEqual(requests[0].memory, []);
    assert.equal(await board.getAttribute("lang"), "hi-IN");
    assert.deepEqual(await media.evaluate((probe) => probe.activity()), [0, 2]);
    const strokes = await media.evaluate((probe) => probe.finish());
    await media.dispose();
    await page.emulateMedia({ reducedMotion: null });
    assert.ok(
      strokes.some((sizes) => sizes.some((size) => size > sizes[0] + 50)),
      "Excalidraw ink should grow while the speech signal plays",
    );
    assert.equal(
      await page.evaluate(
        () => performance.getEntriesByName("chalk.tutor.audio").length,
      ),
      1,
    );
    await page.waitForFunction(() =>
      Array.from(document.fonts).some(
        (f) => f.family.includes("Virgil") && f.status === "loaded",
      ),
    );
    await screenshot("ask-chalk");
    await checkMobile(pane, screenshot, "ask-chalk");

    // Replays use local audio and drawing data. Interrupting leaves the ink visible.
    const hasInk = () => {
      const c = document.querySelector(
        ".chalk-live-board canvas.excalidraw__canvas.static",
      );
      if (!c?.width || !c.height) return false;
      const pixels = c
        .getContext("2d")
        .getImageData(0, 0, c.width, c.height).data;
      for (let i = 0; i < pixels.length; i += 4)
        if (pixels[i + 3] > 40 && pixels[i + 2] > pixels[i] + 30) return true;
      return false;
    };
    await chooseTool("Replay");
    // Stop during the reveal, not on a still-empty first animation frame.
    await button("Ask about 2 मीटर").waitFor({ state: "hidden" });
    await page.waitForFunction(hasInk);
    await stop.click();
    await finished();
    await page.waitForFunction(hasInk);
    assert.equal(requests.length, 1);
    const previousInk = await board.getAttribute("aria-label");
    await input.fill("Unavailable follow-up");
    await send.click();
    await pane.getByText(/couldn’t reach the tutor/).waitFor();
    assert.equal(await input.inputValue(), "Unavailable follow-up");
    assert.equal(await board.getAttribute("aria-label"), previousInk);
    checkRequest(2, "ask");

    await input.fill("Cancel this turn");
    const cancelled = page.waitForRequest((r) => r.url().endsWith("/tutor"));
    await send.click();
    await cancelled;
    await stop.click();
    pending.resolve();
    await finished();
    checkRequest(3, "ask");
    assert.equal(await board.getAttribute("aria-label"), previousInk);
    assert.equal(await video.evaluate((v) => v.currentTime), 2);

    // Exercise pause/resume on the full replay so Stop needn't race the
    // end of the resumed clip. Both steps must return from memory.
    await chooseTool("Replay");
    await button("Pause answer").click();
    await button("Resume answer").click();
    await finished();
    await button("Ask about 2 मीटर").waitFor();
    // The selected Excalidraw label must survive the next drawing in place.
    const label = button("Ask about 1 मीटर");
    const identity = () =>
      label.evaluate((el) => [el.dataset.mark, el.style.left, el.style.top]);
    const before = await identity();
    await label.click();
    const followup = await input.inputValue();
    assert.ok(followup.includes("1 मीटर"));
    assert.equal(requests.length, 3);
    await input.press("Enter");
    const addition = button("Ask about माप 4");
    await addition.waitFor();
    await finished();
    checkRequest(4, "ask");
    const turn = requests.at(-1);
    assert.equal(turn.question, followup);
    assert.ok(turn.previous.some((row) => row.question === typedQuestion));
    assert.equal(
      turn.board.marks.find((m) => m.id === turn.board.focus)?.text,
      "1 मीटर",
    );
    assert.deepEqual(await identity(), before);
    assert.equal(
      await pane.locator(".boardTrace").first().getAttribute("data-mark"),
      before[0],
    );
    await screenshot("ask-chalk-followup");

    // The frame and drawings share one surface. Revisiting a drawing is local.
    await chooseTool("Show lesson frame");
    await idle.waitFor();
    await verifyHeldFrame(reference);
    await chooseTool("Previous drawing");
    await addition.waitFor();
    await chooseTool("Show lesson frame");
    // Tapping the smaller label inside the arrow should work without a chooser.
    const velocity = button("Point to Velocity");
    await velocity.click();
    assert.equal(await velocity.getAttribute("aria-pressed"), "true");
    await button("Clear focus").click();
    assert.equal(await velocity.getAttribute("aria-pressed"), "false");
    await velocity.click();
    assert.equal(requests.length, 4);
    await input.fill("What does this part do?");
    await send.click();
    await label.waitFor();
    await finished();
    checkRequest(5, "ask", "s01:t002");
    assert.equal(requests.at(-1).question, "What does this part do?");
    assert.ok(!requests.at(-1).board);
    assert.equal(await button("Clear focus").count(), 0);
    // Leaving and returning keeps the same lesson, unsent question and board.
    const draft = "Can you mark the halfway point?";
    await input.fill(draft);
    // Embedded browsers can deny fullscreen. Keep the same drawing,
    // constrain focus to the expanded board, and stay in the tutor on exit.
    await page.evaluate(() =>
      Object.defineProperty(document, "fullscreenEnabled", {
        configurable: true,
        value: false,
      }),
    );
    try {
      await button("Fullscreen classroom").click();
      await page.locator(".dl-inline.dl-immersive").waitFor();
      assert.ok(await sidebar.evaluate((el) => !!el.closest("[inert]")));
      await checkRoom();
      await button("Exit fullscreen").click();
      assert.ok(await sidebar.isHidden());
      assert.equal(await input.inputValue(), draft);
      await label.waitFor();
    } finally {
      await page.evaluate(() => delete document.fullscreenEnabled);
    }
    await close.click();
    await video.waitFor();
    assert.equal(await videoTab.getAttribute("aria-selected"), "true");
    assert.ok(await sidebar.isVisible());
    assert.ok(await sidebar.evaluate((el) => !el.closest("[inert]")));
    assert.ok(await pane.isHidden());
    assert.ok(await download.isVisible());
    assert.ok(await composer.isVisible());
    assert.ok(
      await video.evaluate(
        (v, saved) =>
          v === saved && v.paused && v.controls && v.currentTime === 2,
        player,
      ),
    );
    await tutorTab.click();
    await input.waitFor();
    assert.equal(await input.inputValue(), draft);
    await label.waitFor();
    await page.waitForFunction(hasInk);
    assert.equal(requests.length, 5);
    assert.equal(microphones.length, 0);
    await input.clear();
    await chooseTool("Show lesson frame");
    await idle.waitFor();
    await input.press("Escape");
    await pane.waitFor({ state: "hidden" });

    assert.ok(
      await video.evaluate(
        (v) => v.paused && v.controls && v.currentTime === 2,
      ),
    );
    // Reopen and speak first. Opening, selecting voice, and a partial
    // transcript must not submit. Only the first matching final may do so.
    await button("Ask Chalk").click();
    await idle.waitFor();
    assert.equal(await input.inputValue(), "");
    assert.equal(microphones.length, 0);
    assert.equal(requests.length, 5);
    await button("Start voice").click();
    await pane
      .getByText(voiceQuestion.slice(0, 5).trim(), { exact: true })
      .waitFor({ state: "attached" });
    assert.ok(await input.isEditable());
    assert.equal(await input.inputValue(), "");
    assert.equal(requests.length, 5);
    const received = page.waitForResponse((r) => r.url().endsWith("/tutor"));
    finalVoice.resolve();
    await received;
    await pane
      .getByText(voiceQuestion, { exact: true })
      .waitFor({ state: "attached" });
    await finished();
    checkRequest(6, "ask");
    assert.equal(requests.at(-1).question, voiceQuestion);
    assert.equal(
      requests.at(-1).previous.at(-1).question,
      "What does this part do?",
    );
    // A hands-free session stays open across answers. A second Saaras
    // utterance needs neither a new permission prompt nor a new connection.
    const second = page.waitForResponse((r) => r.url().endsWith("/tutor"));
    microphones[0].send("final", voiceFollowup, "2");
    await second;
    await pane
      .getByText(voiceFollowup, { exact: true })
      .waitFor({ state: "attached" });
    await button("Stop listening").click();
    await finished();
    checkMic(1);
    checkRequest(7, "ask");
    assert.equal(requests.at(-1).question, voiceFollowup);
    assert.equal(requests.at(-1).previous.at(-1).question, voiceQuestion);
    assert.ok(requests.at(-1).board.marks.some((m) => m.text === "1 मीटर"));
    for (const turn of requests) {
      for (const row of [...turn.previous, ...turn.memory]) {
        assert.deepEqual(Object.keys(row).sort(), ["answer", "question"]);
      }
    }
    await chooseTool("Forget questions");
    await idle.waitFor();
    assert.equal(await label.count(), 0);
    assert.equal(await button("Recent questions").count(), 0);
    assert.equal(requests.length, 7);
    // Enter directly from the tab while playing. Resume should
    // resume the same player from its held time at the learner's speed.
    await continueFromBookmark({ tutor: true });
    await tutorTab.click();
    await input.waitFor();
    const held = await video.evaluate((v) => v.currentTime);
    assert.ok(held > 2 && (await video.evaluate((v) => v.paused)));
    await button(/^Resume video at /).click();
    await page.waitForFunction((t) => {
      const v = document.querySelector("video");
      return v.controls && !v.paused && v.currentTime > t + 0.05;
    }, held);
    await video.evaluate((v) => v.pause());
    assert.ok(
      await video.evaluate(
        (v, saved) => v === saved && v.playbackRate === 1.25,
        player,
      ),
    );
    await player.dispose();
    assert.equal(requests.length, 7);
    assert.equal(microphones.length, 1);
    await video.evaluate((v) => {
      v.currentTime = 2;
    });
    await page.waitForFunction(() => !document.querySelector("video").seeking);
  }

  async function teach(screenshot) {
    await button("Teach back").click();
    const pane = dialog("Teach back");
    const draft = pane.getByLabel("Your explanation", { exact: true });
    await button("Start explaining").waitFor();
    await button("Type instead").waitFor();
    assert.equal(await pane.locator("select, [role=combobox]").count(), 0);
    assert.ok(!(await draft.isVisible()));
    await pane.getByRole("heading", { name: /[\u0900-\u097f].*\?$/ }).waitFor();
    await screenshot("teach-back");
    await checkMobile(pane, screenshot, "teach-back");
    assert.equal(microphones.length, 1);
    assert.equal(requests.length, 7);
    await button("Start explaining").click();
    await pane.getByText(explanation, { exact: true }).waitFor();
    assert.equal(requests.length, 7);
    await button("Finish explaining").click();
    await pane.getByText("Feedback on attempt 1").waitFor();
    checkMic(2);
    checkRequest(8, "teach_back");
    assert.deepEqual(requests.at(-1).previous, []);
    assert.equal(requests.at(-1).question, explanation);
    await pane.getByText("What to correct", { exact: true }).waitFor();
    await pane.getByText("What you got right", { exact: true }).waitFor();
    await button(/^Replay at /).click();
    await page.waitForFunction(() => {
      const v = document.querySelector("video");
      return !v.paused && v.currentTime < 1.2;
    });
    await page.waitForFunction(() => {
      const v = document.querySelector("video");
      return v.paused && !v.seeking && Math.abs(v.currentTime - 2) < 0.1;
    });
    await button("Revise my answer").click();
    assert.equal(await draft.inputValue(), explanation);
    await draft.fill(revised);
    await button("Check my explanation").click();
    await pane.getByText("Feedback on attempt 2").waitFor();
    checkRequest(9, "teach_back");
    assert.deepEqual(requests.at(-1).previous, []);
    assert.deepEqual(requests.at(-1).memory, []);
    assert.equal(requests.at(-1).question, revised);
    assert.equal(
      await pane.getByText("What to correct", { exact: true }).count(),
      0,
    );
    await continueFromBookmark();
    await button("Teach back").click();
    await button("Type instead").click();
    await draft.waitFor();
    await page.keyboard.press("Escape");
    await pane.waitFor({ state: "hidden" });
    assert.equal(requests.length, 9);
    assert.equal(microphones.length, 2);
  }
  async function quiz(screenshot) {
    const questions = ["दिशा", "दूरी", "वेग"].map((word) => ({
      question: word + " के लिए सही विकल्प चुनें।",
      choices: ["एक", "दो", "तीन", "चार"],
      answer: "दो",
      reason: "तीर को देखिए।",
    }));
    let quizzes = 0;
    const start = requests.length;
    await page.route("**/tutor/quiz", (route) => {
      quizzes++;
      const req = route.request();
      assert.equal(req.method(), "POST");
      assert.ok(req.headers()["idempotency-key"]);
      assert.deepEqual(req.postDataJSON(), { atMs: 2000 });
      return route.fulfill({ json: { title: "गति", questions } });
    });
    await video.evaluate((v) => {
      v.pause();
      v.currentTime = 2;
    });
    await page.waitForFunction(() => !document.querySelector("video").seeking);
    await button("Ask Chalk").click();
    const pane = tutorPanel;
    const quiz = pane.getByRole("region", { name: "Lesson quiz" });
    const input = pane.getByLabel("Ask about this moment");
    const choices = quiz.locator(".pq-choice");
    await chooseTool("Try a quiz");
    await quiz.getByText("Question 1 of 3").waitFor();
    assert.equal(requests.length, start);
    assert.equal(microphones.length, 2);
    const desktop = page.viewportSize();
    for (let i = 0; i < 3; ++i) {
      const item = questions[i];
      await quiz.getByText(item.question, { exact: true }).waitFor();
      assert.equal(await choices.count(), 4);
      assert.ok(await button("Skip").isVisible());
      assert.equal(await button("Check answer").count(), 0);
      if (i === 0) {
        await page.setViewportSize({ width: 360, height: 740 });
        assert.ok(
          await quiz.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
        );
        await screenshot("ask-chalk-quiz-mobile");
        await choices.first().click();
      } else if (i === 1) {
        await input.fill("B");
        await input.press("Enter");
      } else {
        await quiz.getByText("Make a prediction").waitFor();
        await button("Start voice").click();
      }
      // Taps, typed answers and spoken answers get immediate local feedback.
      await quiz.getByText(item.reason, { exact: true }).waitFor();
      assert.equal(await choices.nth(1).getAttribute("data-result"), "right");
      assert.equal(
        await choices.nth(i ? 1 : 0).getAttribute("aria-pressed"),
        "true",
      );
      if (i === 0) {
        assert.equal(
          await choices.first().getAttribute("data-result"),
          "wrong",
        );
        await screenshot("ask-chalk-quiz-feedback-mobile");
        await page.setViewportSize(desktop);
      }
      if (i === 2) await button("Stop listening").click();
      assert.equal(requests.length, start);
      assert.ok(await video.evaluate((v) => v.paused && v.currentTime === 2));
      await button(i === 2 ? "Done" : "Next question").click();
    }
    await quiz.waitFor({ state: "hidden" });
    assert.equal(quizzes, 1);
    checkMic(3);
    // Asking for a quiz in the composer is a local command. Only an explicit
    // explanation should generate a new drawing with the mistake as context.
    await input.fill("Quiz me");
    await input.press("Enter");
    await quiz.getByText("Question 1 of 3").waitFor();
    await button("Skip").click();
    await quiz.getByText("Question 2 of 3").waitFor();
    await choices.first().click();
    assert.equal(quizzes, 2);
    assert.equal(requests.length, start);
    await button("Explain").click();
    await quiz.waitFor({ state: "hidden" });
    await button("Ask about 1 मीटर").waitFor();
    await finished();
    checkRequest(start + 1, "ask");
    const prompt = requests.at(-1).question;
    assert.ok(prompt.includes(questions[1].question));
    assert.ok(prompt.includes(questions[1].choices[0]));
    assert.ok(prompt.includes(questions[1].answer));
    await button("Return to quiz").click();
    await quiz.getByText("Question 2 of 3").waitFor();
    await quiz.getByText(questions[1].reason, { exact: true }).waitFor();
    assert.equal(await choices.first().getAttribute("aria-pressed"), "true");
    assert.equal(await choices.first().getAttribute("data-result"), "wrong");
    assert.equal(await choices.nth(1).getAttribute("data-result"), "right");
    assert.equal(quizzes, 2);
    assert.equal(requests.length, start + 1);
    await button("Close quiz").click();
    await quiz.waitFor({ state: "hidden" });
    await button("Ask about 1 मीटर").waitFor();
    await button("Fullscreen classroom").click();
    await button("Exit fullscreen").waitFor();
    await page.waitForFunction(() => {
      const room = document.querySelector(".dl-inline");
      return (
        (document.fullscreenElement === room ||
          room.classList.contains("dl-immersive")) &&
        room.clientWidth >= innerWidth - 2
      );
    });
    await checkRoom();
    await screenshot("ask-chalk-fullscreen");
    await page.keyboard.press("Escape");
    await button("Fullscreen classroom").waitFor();
    await pane.locator(".boardGlass").focus();
    const camera = pane.getByRole("group", { name: "Board view" });
    await camera.getByRole("button", { name: "Zoom in" }).click();
    await camera.getByRole("button", { name: "Fit whole board" }).click();
    await chooseTool("Edit drawing");
    await pane.locator(".surface.editing").waitFor();
    await button("Done editing").click();
    await tools.click();
    const rate = pane.getByLabel("Speech and drawing speed");
    await rate.selectOption("1.5");
    await button("Replay").click();
    await stop.waitFor();
    await finished();
    await tools.click();
    await rate.selectOption("1");
    await tools.click();
    assert.equal(requests.length, start + 1);

    // Teach back on the canvas uses the same composer. It should neither
    // open a second chat nor send private drawing history for assessment.
    await chooseTool("Teach back");
    const teachBack = pane.getByRole("region", { name: "Teach back" });
    await teachBack.waitFor();
    assert.equal(microphones.length, 3);
    await input.fill(explanation);
    await input.press("Enter");
    await teachBack.getByText("The arrow points to the right.").waitFor();
    checkRequest(start + 2, "teach_back", undefined, false);
    assert.deepEqual(requests.at(-1).previous, []);
    assert.deepEqual(requests.at(-1).memory, []);
    await screenshot("ask-chalk-teach-back");
    await button("Done").click();
    await button("Ask about 1 मीटर").waitFor();
    assert.equal(requests.length, start + 2);
    await close.click();
    await pane.waitFor({ state: "hidden" });
  }
  return { ask, teach, quiz };
}
