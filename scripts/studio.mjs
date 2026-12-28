// Driven by check_studio.py with a temporary login. No provider credentials in Chrome.
import { pathFlow } from "../studio/tests/paths.mjs";
import { progressFlow } from "../studio/tests/progress.mjs";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { chromium } from "playwright";
import { observeMedia } from "./media-events.mjs";
import { checkVisualPractice } from "../studio/tests/visual.mjs";

const savedOnly = process.env.CHECK_MODE === "saved";
const fresh = process.env.CHECK_MODE === "fresh";
const live = savedOnly || fresh || process.env.CHECK_MODE === "live";
const base = process.env.CHECK_ORIGIN;
assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/);
const mode = fresh ? "fresh" : live ? "live" : "offline";
const seconds = fresh ? Number(process.env.CHECK_SECONDS) : 30;
const topics =
  live && !fresh
    ? ["Why the sky is blue", "How does a fixed pulley lift a bucket?"]
    : JSON.parse(process.env.CHECK_TOPICS);
assert.ok(Array.isArray(topics) && topics.length && seconds > 0);
const voiceFile = process.env.CHECK_VOICE_FILE;
const voiceMs = Number(process.env.CHECK_VOICE_MS);
if (voiceFile) {
  assert.ok(voiceMs > 0 && voiceMs < 25000);
  assert.ok(!live || (fresh && topics.length === 1));
}
const trial = fresh && process.env.BENCH_OUTPUT;
const fromNotes = Boolean(trial && process.env.CHECK_NOTES);
const dir =
  trial ||
  "outputs/studio-" +
    mode +
    (fresh ? "/" + new Date().toISOString().replaceAll(":", "-") : "");
await mkdir(dir, { recursive: true });
if (fresh) console.log("Private benchmark report: " + dir + "/report.json");
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  ignoreDefaultArgs: ["--mute-audio"],
  args: voiceFile
    ? [
        "--use-fake-device-for-media-stream",
        "--use-fake-ui-for-media-stream",
        "--use-file-for-fake-audio-capture=" + voiceFile + "%noloop",
      ]
    : [],
});
const page = await browser.newPage({
  viewport: { width: 1365, height: 768 },
  serviceWorkers: "block",
});
page.setDefaultTimeout(12000);
const button = (name) =>
  page.getByRole("button", { name, exact: typeof name === "string" });
const screenshot = (name) =>
  page.screenshot({ animations: "disabled", path: dir + "/" + name + ".png" });
const report = {
  mode,
  targetSeconds: seconds,
  browser: browser.version(),
  lessons: [],
  errors: [],
  passed: false,
};
let step = "boot";
page.on("pageerror", (err) => report.errors.push(err.name));
page.on("console", (msg) => {
  if (msg.text().includes("Content Security Policy")) report.errors.push("CSP");
});
// Permit exactly one provider-backed action per explicit button click. This also
// catches accidental auto-submit on transcription and duplicate clicks before spending.
let expectedPost;
let analyzeOnce = false;
await page.route("**/*", (route) => {
  const req = route.request();
  const { origin, pathname } = new URL(req.url());
  if (origin !== base) return route.abort();
  if (trial && req.method() === "POST" && pathname.endsWith("/analyze")) {
    if (!analyzeOnce) {
      report.errors.push("Unexpected or duplicate analysis");
      return route.abort();
    }
    analyzeOnce = false;
  }
  if (
    req.method() === "POST" &&
    (pathname === "/v1/dictation" ||
      pathname === "/v1/jobs/generate" ||
      pathname.endsWith("/resume"))
  ) {
    if (expectedPost !== pathname) {
      report.errors.push("Unexpected or duplicate submission");
      return route.abort();
    }
    expectedPost = undefined;
  }
  return route.continue();
});
await page.addInitScript(observeMedia);
const write = () =>
  writeFile(dir + "/report.json", JSON.stringify(report, null, 2));
async function signIn(username) {
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(process.env.CHECK_PASSWORD);
  await button("Sign in").click();
  await page.getByRole("heading", { name: /What should/ }).waitFor();
}
async function select(name, label) {
  await page.getByRole("combobox", { name }).click();
  await page.getByRole("option", { name: label, exact: true }).click();
}
async function selectLanguage(code) {
  const language = page.getByLabel("Lesson language", { exact: true });
  await language.selectOption(code);
  assert.equal(await language.inputValue(), code);
}
async function setup() {
  await page.goto(base);
  step = "login";
  await signIn("Student");
  if (!live) {
    step = "private-notes";
    await button("Attach PDF").click();
    await page.locator('input[type="file"][aria-label="Upload PDF"]').setInputFiles(process.env.CHECK_NOTES);
    await page.getByRole("img", {name:"PDF page 1"}).waitFor();
    await button("Next page").click();
    await page.getByRole("img", {name:"PDF page 2"}).waitFor();
    await button("Extracted text").click();
    await page.getByText(/One of four equal pieces/).waitFor();
    await button("Key concepts").click();
    assert.equal(await button("Analyze notes").isDisabled(), true);
    await page.getByLabel("I agree to paid analysis with Sarvam").check();
    await button("Analyze notes").click();
    await page.getByRole("heading", {name:"A quarter",exact:true}).waitFor();
    await button("Page 2").click();
    await page.getByRole("img", {name:"PDF page 2"}).waitFor();
    await button("Attach notes").click();
    await button("Preview notes").click();
    await page.getByRole("img", {name:"PDF page 1"}).waitFor();
    const library = await (await page.request.get(base + "/v1/documents")).json();
    assert.equal(library.length, 1);
    const file = base + "/v1/documents/" + library[0].id + "/file";
    assert.deepEqual(await (await page.request.get(file)).body(), await readFile(process.env.CHECK_NOTES));
    await button("Delete notes").click();
    await button("Delete PDF").click();
    await button("Upload PDF").waitFor();
    await button("Close notes").click();
    assert.equal((await page.request.get(file)).status(), 404);
    console.log("Private PDF upload, preview, extraction, attachment and deletion passed.");
  }
  if (fresh) {
    // A linked account can have non-default settings. Check before spending any credits.
    const settings = await page.request.get(base + "/v1/settings");
    assert.equal(settings.status(), 200);
    const { quality, pace } = await settings.json();
    assert.equal(quality, "high");
    assert.equal(pace, "normal");
  }
  await screenshot("home");
  await button("Collapse sidebar").click();
  await page.locator('button[title="Expand sidebar"]').click();
  await button("How neurons communicate").click();
  assert.equal(
    await page.locator("textarea").inputValue(),
    "How neurons communicate",
  );
  await button("New chat").click();
  step = "options";
  await selectLanguage("en-IN");
  await button("Video options").click();
  await select("Bulbul voice", "Dev · Conversational");
  await page.keyboard.press("Escape");
  await button("New chat").click();
  if (!live) {
    step = "preferences";
    await button("Settings").click();
    await select("Default duration", "30 sec");
    await button("Narration").click();
    await select("Narration pace", "slow");
    await button("Scene images").click();
    await select("Pruna image quality", "Standard");
    await screenshot("settings");
    await button("Save preferences").click();
    await page.getByText("Preferences saved.").waitFor();
    await page.reload();
    await page.locator("textarea").waitFor();
    assert.equal(await page.getByLabel("Target length").inputValue(), "30");
    await page.getByText("Pruna · Standard").waitFor();
  }
}
async function dictate(run, reference) {
  const field = page.locator("textarea");
  assert.equal(await field.inputValue(), "");
  const voice = (run.dictation = {});
  const started = Date.now();
  await button("Start voice input").click();
  const stop = button("Stop and transcribe");
  await stop.waitFor();
  // Play out the actual file once. Permission is granted only on this fake device.
  await page.waitForTimeout(voiceMs);
  const stopped = Date.now();
  voice.recordingMs = stopped - started;
  expectedPost = "/v1/dictation";
  const [response] = await Promise.all([
    page.waitForResponse(base + expectedPost, { timeout: 60000 }),
    stop.click(),
  ]);
  voice.status = response.status();
  voice.responseMs = Date.now() - stopped;
  assert.equal(voice.status, 200);
  const request = response.request();
  assert.equal(await request.headerValue("x-chalk-language"), run.language);
  assert.equal(await request.headerValue("content-type"), "audio/wav");
  voice.uploadBytes = (await request.sizes()).requestBodySize;
  const { transcript } = await response.json();
  assert.ok(typeof transcript === "string" && transcript.trim().length >= 8);
  await page.waitForFunction(
    (text) => document.querySelector("textarea")?.value.trim() === text,
    transcript.trim(),
  );
  voice.draftMs = Date.now() - stopped;
  voice.characters = transcript.length;
  const words = (s) =>
    s
      .normalize()
      .toLowerCase()
      .replace(/[\s\p{P}]+/gu, " ")
      .trim();
  if (reference) {
    voice.referenceMatched = words(transcript) === words(reference);
    assert.ok(voice.referenceMatched);
  }
  await button("Start voice input").waitFor();
  await screenshot("transcript");
  assert.deepEqual(report.errors, []);
  return transcript.trim().normalize();
}
async function waitForPlayback(phase, timeout) {
  const outcome = await page.waitForFunction(
    (phase) => {
      const stats = window.chalkBenchmark;
      const hasButton = (label) =>
        [...document.querySelectorAll("button")].some(
          (el) => el.textContent.trim() === label,
        );
      if (
        stats.error ||
        hasButton("Retry playback") ||
        [...document.querySelectorAll('[role="alert"]')].some((el) =>
          el.textContent.includes("Generation stopped"),
        )
      )
        return "failed";
      if (phase === "start")
        return (stats.playing || hasButton("Play with sound")) && "ok";
      if (phase === "progress") return stats.position >= 4 && "ok";
      return stats.ended && "ok";
    },
    phase,
    { timeout },
  );
  assert.equal(await outcome.jsonValue(), "ok");
}
async function lesson(index) {
  step = "compose-" + index;
  await page.reload();
  await page.locator("textarea").waitFor();
  // A refresh from the previous page can still be in flight. A dedicated
  // snapshot after reload cannot lose its body during navigation.
  const listed = await page.request.get(base + "/v1/jobs");
  assert.equal(listed.status(), 200);
  let batch = await listed.json();
  let saved;
  if (live && !fresh) {
    for (;;) {
      saved = batch.items.find((row) => row.details?.topic === topics[index]);
      if (saved || !batch.cursor) break;
      const next = await page.request.get(
        base + "/v1/jobs?cursor=" + encodeURIComponent(batch.cursor),
      );
      assert.equal(next.status(), 200);
      batch = await next.json();
    }
    if (savedOnly) assert.ok(saved, "Requested lesson missing");
  }
  const replay = saved?.status === "complete";
  const recovery = !!saved && !replay;
  const dictated = Boolean(voiceFile && (fresh || index === 1));
  const run = {
    mode: replay ? "saved" : recovery ? "resumed" : "fresh",
    language: dictated && !live ? "hi-IN" : process.env.CHECK_LANGUAGE,
  };
  report.lessons.push(run);
  const existing = saved
    ? page
        .locator('button[title="' + topics[index] + '"][aria-label*="Status:"]')
        .first()
    : null;
  await page.getByLabel("Target length").selectOption(String(seconds));
  await selectLanguage(run.language);
  if ((!live || fromNotes) && index === 0) {
    const attaching = Date.now();
    step = "attach-" + index;
    await button("Attach PDF").click();
    await page.locator('input[type="file"][aria-label="Upload PDF"]').setInputFiles(process.env.CHECK_NOTES);
    await button("Key concepts").click();
    await page.getByLabel("I agree to paid analysis with Sarvam").check();
    analyzeOnce = fromNotes;
    await button("Analyze notes").click();
    if (fromNotes) {
      const outline = page.getByRole("heading", { name: "Key concepts", exact: true });
      await outline.or(page.getByRole("alert")).first().waitFor({ timeout: 210000 });
      assert.ok(await outline.isVisible());
      assert.equal(analyzeOnce, false);
      run.notesReadyMs = Date.now() - attaching;
      await screenshot("outline");
    } else {
      await page.getByRole("heading", { name: "A quarter", exact: true }).waitFor();
    }
    await button("Attach notes").click();
    await page.getByLabel("Study mode").selectOption("teach");
    assert.ok(await button("Generate video").isEnabled());
  }
  if (recovery) {
    assert.ok(saved.canResume);
    await existing.click();
    await button("Resume").waitFor();
  } else if (!replay) {
    if (dictated) {
      step = "dictation-" + index;
      topics[index] = await dictate(run, topics[index]);
    } else if (live && !fresh && index === 0)
      await button("Why the sky is blue").click();
    else await page.locator("textarea").fill(topics[index]);
  }
  let id = saved?.id;
  const times = {};
  let lastRunning = 0;
  let lastRevision = -1;
  const observe = async (r) => {
    const path = new URL(r.url()).pathname;
    const now = Date.now();
    if (!r.ok() || !id || r.request().method() !== "GET") return;
    const job = "/v1/jobs/" + id;
    if (path === job + "/index.m3u8") times.playlist ??= now;
    if (path.startsWith(job + "/segments/") && path.endsWith(".ts"))
      times.firstSegment ??= now;
    // Both the detail poll and the less frequent library refresh can update the player.
    if (path !== job && path !== "/v1/jobs") return;
    const data = await r.json().catch(() => null);
    const row =
      path === job ? data : data?.items.find((item) => item.id === id);
    if (!row || row.updatedAt < lastRevision) return;
    lastRevision = row.updatedAt;
    run.status = row.status;
    run.attempt = row.attempt;
    if (row.status === "running") {
      times.running ??= now;
      lastRunning = Math.max(lastRunning, r.request().timing().startTime);
    }
    if (row.status === "complete") times.complete ??= now;
    if (row.status === "failed") {
      times.failed ??= now;
      run.failure = row.error;
      run.canResume = row.canResume;
    }
    if (row.totalSeconds) run.seconds = row.totalSeconds;
    run.segments = row.segments.length;
    if (run.segments) times.firstSegmentPublished ??= now;
  };
  // Capture the actual click, excluding Playwright's actionability checks.
  await page.evaluate(() => {
    document.addEventListener(
      "click",
      () => {
        window.chalkStart = Date.now();
      },
      { capture: true, once: true },
    );
  });
  const snapshot = async () => {
    const sample = await page.evaluate(() => ({
      ...window.chalkBenchmark,
      start: window.chalkStart,
      now: Date.now(),
    }));
    const { start, now, playing, ended, audioSeen, waitingSince, ...stats } =
      sample;
    if (!start) return;
    if (playing) {
      times.playing = playing;
      // Completion observed later is insufficient. Require a new running poll after playback.
      run.runningObservedAfterPlay = lastRunning > playing;
    }
    if (ended) times.ended = ended;
    if (audioSeen) times.firstAudioDecoded = audioSeen;
    run.elapsedMs = now - start;
    for (const [name, at] of Object.entries(times))
      run[name + "Ms"] = at - start;
    Object.assign(run, stats);
    run.openWaitMs = waitingSince ? now - waitingSince : 0;
    run.stallsOver250ms = [...stats.waitsMs, run.openWaitMs].filter(
      (ms) => ms > 250,
    ).length;
    if (!replay)
      run.under30s = !!(
        playing &&
        !run.manual &&
        !run.muted &&
        run.audioDecoded &&
        run.firstSegmentMs <= run.playingMs &&
        run.playingMs < 30000
      );
    await write();
  };
  page.on("response", observe);
  try {
    step = "submit-" + index;
    if (replay) {
      await existing.click();
      await page.locator("video").evaluate((v) => v.play());
      run.seconds = saved.totalSeconds;
      run.segments = saved.segments.length;
    } else {
      expectedPost = recovery
        ? "/v1/jobs/" + id + "/resume"
        : "/v1/jobs/generate";
      const [accepted] = await Promise.all([
        page.waitForResponse((r) => {
          if (
            r.url() !==
            base +
              (recovery ? "/v1/jobs/" + id + "/resume" : "/v1/jobs/generate")
          )
            return false;
          times.accepted = Date.now();
          return true;
        }),
        button(recovery ? "Resume" : "Generate video").click(),
      ]);
      run.submissionStatus = accepted.status();
      assert.equal(run.submissionStatus, 202);
      const submission = await accepted.json();
      id = submission.id;
      assert.match(id, /^[a-zA-Z0-9_-]+$/);
      run.jobId = id;
      if (fresh) {
        assert.equal(submission.status, "queued");
        assert.ok(
          !batch.items.some((row) => row.id === id),
          "Unexpected job reuse",
        );
      }
      if (!recovery) {
        const body = accepted.request().postDataJSON();
        if (fromNotes) assert.equal(body.study?.mode, "teach");
        assert.equal(body.seconds, seconds);
        assert.equal(body.topic, topics[index]);
        assert.equal(body.language, run.language);
        run.voice = body.voice;
        assert.equal(body.quality, live ? "high" : "medium");
        assert.equal(body.pace, live ? "normal" : "slow");
        run.quality = body.quality;
        run.pace = body.pace;
      }
      await snapshot();
      await page
        .getByLabel("Video progress")
        .or(page.getByRole("alert"))
        .first()
        .waitFor();
      await screenshot("generating-" + index);
    }
    step = "play-" + index;
    await waitForPlayback("start", 300000);
    if (await button("Play with sound").isVisible()) {
      run.manual = true;
      await button("Play with sound").click();
    }
    await snapshot();
    await waitForPlayback("progress", 30000);
    await screenshot("playing-" + index);
    await waitForPlayback("end", Math.max(100000, seconds * 2000 + 30000));
    await page.getByRole("link", { name: "Download MP4" }).waitFor();
    await screenshot("finished-" + index);
    if (!saved) {
      const status = await page.request.get(base + "/v1/jobs/" + id);
      const row = await status.json();
      assert.equal(row.status, "complete");
      if (!live && index === 0) {
        assert.equal(row.details.study.mode,"teach");
        assert.deepEqual(row.sourceIds,[["c1"],["c2"]]);
      }
      if (fromNotes) {
        assert.equal(row.details.study.mode, "teach");
        assert.ok(row.sourceIds?.length > 0 && row.sourceIds.every((ids) => ids.length > 0));
        run.citedScenes = row.sourceIds.length;
      }
      assert.equal(row.details.language, run.language);
      assert.equal(row.details.voice, run.voice);
      assert.equal(row.details.topic, topics[index].normalize());
    }
  } finally {
    page.off("response", observe);
    await snapshot().catch(() => {});
  }
  console.log(JSON.stringify({ ...run, jobId: undefined }));
  assert.equal(run.maxPlayers, 1);
  assert.equal(run.audioDecoded, true);
  assert.equal(run.muted, false);
  assert.equal(run.resets, 0);
  assert.ok(run.startSeconds < 0.5 && run.endedMs > run.playingMs);
  assert.ok(run.frames > 0 && !run.error);
  assert.ok(
    replay ||
      (run.playlistMs && run.firstSegmentMs <= run.playingMs && run.completeMs),
  );
  assert.ok(Math.abs(run.position - run.seconds) < 0.1);
  step = "download-" + index;
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Download MP4" }).click(),
  ]);
  const file = await readFile(await download.path());
  const url = base + "/v1/jobs/" + id + "/lesson.mp4";
  const range = await page.request.get(url, {
    headers: { Range: "bytes=0-511" },
  });
  assert.equal(range.status(), 206);
  assert.ok(file.subarray(0, 512).equals(await range.body()));
  run.downloadBytes = file.length;
  if (trial) run.downloadSha256 = createHash("sha256").update(file).digest("hex");
  if (!live && index === 0) {
    step = "source-pages";
    await button("Sources").click();
    await button(/Seek to scene 1 at/).click();
    await button("Page 1").click();
    await page.getByRole("img", {name:"PDF page 1"}).waitFor();
    await button("Close source page").click();
    await button(/Seek to scene 2 at/).click();
    await button("Page 2").click();
    await page.getByRole("img", {name:"PDF page 2"}).waitFor();
    await button("Close source page").click();
    await button("Sources").click();
    step = "note-practice";
    await button("Practice").click();
    const options = page.getByRole("group", { name: "Answer choices" });
    await options.getByText("Two", { exact: true }).click();
    await button("Replay explanation").waitFor();
    await button("Next question").click();
    await options.getByText("One quarter", { exact: true }).click();
    await button("See results").click();
    await button("Retry missed concepts").click();
    await options.getByText("Four", { exact: true }).click();
    await button("See results").click();
    await page.getByText("1 of 1 correct", { exact: true }).waitFor();
    await button("Practice").click();
    assert.equal(await page.locator("video").count(), 1);
  }
  assert.deepEqual(report.errors, []);
  await write();
  return { id, url };
}
async function gallery(items) {
  step = "sidebar-search";
  const search = page.getByPlaceholder("Search chats");
  await search.fill("absent-query-d9829a");
  await page.getByText("No chats match your search.").waitFor();
  await search.fill(topics[0]);
  await page
    .locator('button[title="' + topics[0] + '"]')
    .first()
    .waitFor();
  await search.fill("");
  step = "gallery";
  await button(/^Gallery/).click();
  const cards = button(/^Open video:/);
  await cards.nth(1).waitFor();
  const postersReady = () =>
    page.waitForFunction(() => {
      const posters = [
        ...document.querySelectorAll("main img[src$='poster.jpg']"),
      ].slice(0, 2);
      return (
        posters.length === 2 &&
        posters.every((v) => v.naturalWidth === 640) &&
        [...document.querySelectorAll("main video")].every((v) => v.muted)
      );
    });
  await postersReady();
  await screenshot("gallery");
  const active = page
    .locator('button[title="' + topics[1] + '"][aria-label^="Open video:"]')
    .first();
  await active.hover();
  await page.waitForFunction(() =>
    [...document.querySelectorAll("video")].some((v) => v.muted && !v.paused),
  );
  await active.click();
  await page.waitForFunction(
    () =>
      document.querySelectorAll("video").length === 1 &&
      document.querySelector("video").readyState > 0,
  );
  assert.equal(await page.locator("video").getAttribute("src"), items[1].url);
  await page.locator("video").evaluate(async (v) => {
    v.currentTime = 2;
    await v.play();
  });
  await page.waitForFunction(
    () => document.querySelector("video").currentTime > 2.5,
  );
  step = "pause-and-review";
  const video = page.locator("video");
  await video.evaluate((v) => {
    v.playbackRate = 1.25;
  });
  const context = page.waitForResponse((r) =>
    r.url().includes("/context?atMs="),
  );
  await button("Pause & review").click();
  const cue = await (await context).json();
  const saved = await video.evaluate((v) => v.currentTime);
  assert.ok(Math.abs(cue.atMs - saved * 1000) < 2);
  assert.ok(await video.evaluate((v) => v.paused && !v.controls));
  await button(/^Continue from/).click();
  await page.waitForFunction(
    (t) => document.querySelector("video").currentTime > t + 0.15,
    saved,
  );
  assert.ok(await video.evaluate((v) => v.controls && v.playbackRate === 1.25));
  assert.equal(await video.getAttribute("src"), items[1].url);
  // Offline browser contract. The preceding review used the real owner endpoint.
  const reviewUrl = "**/context?atMs=*";
  if (!live) {
    // Never persist fixture outcomes in a live account.
    step = "visual-practice";
    await checkVisualPractice(page, reviewUrl, cue);
    report.visualPractice = true;
  }
  step = "pause-and-review";
  const tutorUrl = "**/tutor";
  await page.route(reviewUrl, (route) =>
    route.fulfill({
      json: {
        ...cue,
        tutor: true,
        tutorLanguages: { "hi-IN": "हिन्दी", "en-IN": "English" },
        regions: [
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
        ],
      },
    }),
  );
  const requests = [];
  const pendingTurn = Promise.withResolvers();
  const intercepted = Promise.withResolvers();

  await page.route(tutorUrl, async (route) => {
    requests.push(route.request().postDataJSON());
    const { question, intent } = requests.at(-1);
    if (question === "Unavailable follow-up")
      return route.fulfill({ status: 503, body: "" });
    if (question === "Cancel this turn") {
      intercepted.resolve();
      await pendingTurn.promise;
    }
    const check = intent === "check";
    const teaching = intent === "teach_back";
    const events = (check || teaching ? [1] : [1, 2, 3]).map((i) => ({
      type: "step",
      step: {
        heading: "Motion " + i,
        say: check ? "Which direction will it move?" : "Left to right.",
        draw: [
          {
            kind: "arrow",
            color: "blue",
            text: "",
            points: [100, 100 * i, 800, 100 * i],
          },
        ],
      },
    }));
    const done = { type: "done" };
    if (teaching) {
      const revised = requests.at(-1).question === "The arrow tip points right.";
      done.feedback = {
        strength: "You identified the moving object.",
        misconception: revised ? "" : "The arrow points to the right.",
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
  await button("Pause & review").click();
  const ask = page.getByLabel("Ask about this moment");
  await button("Point to Velocity").click();
  const chooser = page.getByRole("dialog", {
    name: "Which part did you mean?",
  });
  await chooser.getByRole("button", { name: /Blue arrow/ }).click();
  await page.getByLabel("Explanation level").selectOption("advanced");
  await page.getByLabel("Speak to Chalk in").selectOption("en-IN");
  await page.getByLabel("Answer in").selectOption("hi-IN");
  await button("Explain this part").click();
  assert.equal(await ask.inputValue(), "What does this part do?");
  await ask.fill("");
  await page.getByText("What if something changes?", { exact: true }).click();
  await page.getByLabel("Change one thing about the selected part").fill("The arrow reverses.");
  assert.ok(await button("Ask Chalk to check").isDisabled());
  await page.getByLabel("What do you predict will happen?").fill("It points left.");
  assert.equal(requests.length, 0);
  await button("Ask Chalk to check").click();
  await page.locator(".chalk-live-board").waitFor();
  await button("Stop answer").waitFor({ state: "hidden", timeout: 20000 });
  await button(/1 · Motion/).click();
  assert.equal(requests[0].language, "hi-IN");
  assert.equal(requests[0].questionLanguage, "en-IN");
  assert.equal(requests[0].region, "s01:g001");
  assert.equal(requests[0].level, "advanced");
  await button("Replay this step").click();
  await button("Stop answer").click();
  assert.equal(requests.length, 1);
  await button("Ask about step 1").click();
  assert.match(await ask.inputValue(), /Left to right/);
  await page.getByLabel("Answer in").selectOption("en-IN");
  await page.locator(".chalk-point button").click();
  assert.equal(
    await page.locator(".chalk-steps [aria-pressed=true]").count(),
    1,
  );
  const lastBoard = page.locator("canvas.chalk-live-board");
  // Stopping replay immediately must not leave a blank canvas.
  await page.waitForFunction(() => {
    const c = document.querySelector("canvas.chalk-live-board");
    return c
      ?.getContext("2d")
      .getImageData(0, 0, c.width, c.height)
      .data.some((n) => n > 0);
  });
  const previousInk = await lastBoard.getAttribute("aria-label");
  const pauseTime = await video.evaluate((v) => v.currentTime);
  await ask.fill("Unavailable follow-up");
  await button("Ask Chalk").click();
  await page.getByText(/couldn’t reach the tutor/).waitFor();
  assert.equal(await ask.inputValue(), "Unavailable follow-up");
  assert.equal(await lastBoard.getAttribute("aria-label"), previousInk);
  assert.equal(await lastBoard.getAttribute("lang"), "hi-IN");
  assert.equal(await button(/1 · Motion/).getAttribute("aria-pressed"), "true");
  const cancelledRequest = page.waitForRequest(
    (req) =>
      req.url().endsWith("/tutor") &&
      req.postDataJSON().question === "Cancel this turn",
  );
  await ask.fill("Cancel this turn");
  await button("Ask Chalk").click();
  await cancelledRequest;
  await intercepted.promise;
  assert.equal(requests.at(-1).question, "Cancel this turn");
  await button("Stop answer").click();
  pendingTurn.resolve();
  assert.equal(await lastBoard.getAttribute("aria-label"), previousInk);
  assert.equal(await video.evaluate((v) => v.currentTime), pauseTime);
  assert.equal(requests.length, 3);
  await button("Close review and stay paused").click();
  await button("Pause & review").click();
  await page.getByText("Recent questions", { exact: true }).waitFor();
  assert.equal(
    await page.getByLabel("Explanation level").inputValue(),
    "advanced",
  );
  await button("Test me").click();
  assert.match(await ask.inputValue(), /understanding/);
  await button("Ask Chalk").click();
  await page
    .getByText("Which direction will it move?", { exact: true })
    .waitFor();
  assert.equal(await page.locator(".chalk-steps button").count(), 1);
  await button("Stop answer").click();
  assert.equal(requests.length, 4);
  assert.equal(requests.at(-1).language, "en-IN");
  assert.equal(requests.at(-1).intent, "check");
  assert.equal(requests.at(-1).region, undefined);
  assert.equal(requests.at(-1).previous.length, 1);
  assert.match(requests[0].question, /The arrow reverses[.]\s+My prediction: It points left[.]/);
  assert.equal(requests.at(-1).previous[0].question, requests[0].question);
  await button("Close review and stay paused").click();
  if (!live) {
    step = "teach-back";
    await button("Teach back").click();
    const draft = page.getByLabel("Your explanation", { exact: true });
    await draft.fill("The arrow points left.");
    await button("Check my explanation").click();
    await page.getByText("Feedback on attempt 1").waitFor();
    assert.equal(requests.at(-1).intent, "teach_back");
    assert.deepEqual(requests.at(-1).previous, []);
    assert.equal(requests.at(-1).spoken, true);
    await page.getByText("What to correct", { exact: true }).waitFor();
    await page.getByText("What you got right", { exact: true }).waitFor();
    const beforeReplay = await video.evaluate((v) => v.currentTime);
    await button(/^Replay at /).click();
    await page.waitForFunction(() => {
      const v = document.querySelector("video");
      return !v.paused && v.currentTime < 1.2;
    });
    await page.waitForFunction((time) => {
      const v = document.querySelector("video");
      return v.paused && !v.seeking && Math.abs(v.currentTime - time) < 0.1;
    }, beforeReplay);
    await button("Revise my answer").click();
    assert.equal(await draft.inputValue(), "The arrow points left.");
    await draft.fill("The arrow tip points right.");
    await button("Check my explanation").click();
    await page.getByText("Feedback on attempt 2").waitFor();
    assert.equal(requests.length, 6);
    assert.deepEqual(requests.at(-1).previous, []);
    assert.deepEqual(requests.at(-1).memory, []);
    assert.equal(requests.at(-1).question, "The arrow tip points right.");
    assert.equal(
      await page.getByText("What to correct", { exact: true }).count(),
      0,
    );
    await button("Close review and stay paused").click();
    report.teachBack = true;
  }
  await page.unroute(reviewUrl);
  await page.unroute(tutorUrl);
  assert.ok(await video.evaluate((v) => v.paused && v.controls));
  report.review = true;
  if (!live) {
    step = "revision";
    await progressFlow(page, button, screenshot, items);
    report.revision = true;
  }
  await button("Delete").click();
  await button("Cancel").click();
  await page.getByRole("alertdialog").waitFor({ state: "hidden" });
  step = "mobile";
  await page.setViewportSize({ width: 390, height: 844 });
  await screenshot("mobile-player");
  await button("Open navigation").click();
  await button(/^Gallery/).click();
  await cards.nth(1).waitFor();
  await postersReady();
  await screenshot("mobile-gallery");
  await button("Open navigation").click();
  await button("New chat").click();
  await page.getByRole("heading", { name: /What should/ }).waitFor();
  await screenshot("mobile-home");
  assert.ok(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  );
  await page.setViewportSize({ width: 1365, height: 768 });
  if (!live) {
    step = "learning-paths";
    await pathFlow(page, button, screenshot);
    step = "delete";
    for (const item of items) {
      await button(/^Gallery/).click();
      await page
        .locator('video[src*="' + item.id + '"]')
        .locator("..")
        .locator("..")
        .click();
      await button("Delete").click();
      await page
        .getByRole("alertdialog")
        .getByRole("button", { name: "Delete" })
        .click();
      await page.getByRole("alertdialog").waitFor({ state: "hidden" });
      assert.equal((await page.request.get(item.url)).status(), 404);
    }
  }
  step = "isolation";
  await button("Sign out").click();
  await page.getByLabel("Username").waitFor();
  assert.equal((await page.request.get(items[0].url)).status(), 401);
  await signIn("Visitor");
  if (!live) {
    const empty = await page.request.get(base + "/v1/revision");
    assert.equal(empty.status(), 200);
    assert.deepEqual((await empty.json()).items, []);
  }
  await page.getByText("No chats yet. Start one above.").waitFor();
  assert.equal((await page.request.get(items[0].url)).status(), 404);
  for (const endpoint of ["sources", "practice"]) {
    const url = base + "/v1/jobs/" + items[0].id + "/" + endpoint;
    assert.equal((await page.request.get(url)).status(), 404);
  }
  assert.equal(await page.getByLabel("Target length").inputValue(), "60");
}
try {
  await setup();
  const items = [];
  for (let i = 0; i < topics.length; i++) items.push(await lesson(i));
  if (!fresh) await gallery(items);
  assert.deepEqual(report.errors, []);
  report.passed = true;
} catch (e) {
  report.failedStep = step;
  report.failure = e.name;
  await screenshot("failure").catch(() => {});
  process.exitCode = 1;
  console.error(
    step,
    e.name,
    e.stack
      ?.split("\n")
      .filter((x) => x.includes("studio.mjs:") || x.includes("studio/tests/"))
      .map((x) => x.split("/").at(-1)),
  );
} finally {
  await write();
  await browser.close();
}
