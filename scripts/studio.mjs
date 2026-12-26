// Driven by check_studio.py with a temporary login. No provider credentials in Chrome.
import assert from "node:assert/strict";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { chromium } from "playwright";
import { observeMedia } from "./media-events.mjs";

const savedOnly = process.env.CHECK_MODE === "saved";
const live = savedOnly || process.env.CHECK_MODE === "live";
const base = process.env.CHECK_ORIGIN;
assert.match(base, /^http:\/\/127\.0\.0\.1:\d+$/);
const mode = live ? "live" : "offline";
const topics = live
  ? ["Why the sky is blue", "How does a fixed pulley lift a bucket?"]
  : ["What is one quarter?", "How do I find the area of a rectangle?"];
const dir = "outputs/studio-" + mode;
await mkdir(dir, { recursive: true });
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  ignoreDefaultArgs: ["--mute-audio"],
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
await page.route("**/*", (route) =>
  new URL(route.request().url()).origin === base
    ? route.continue()
    : route.abort(),
);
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
async function setup() {
  await page.goto(base);
  step = "login";
  await signIn("Student");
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
async function lesson(index) {
  step = "compose-" + index;
  const list = page.waitForResponse((r) => r.url() === base + "/v1/jobs");
  await page.reload();
  await page.locator("textarea").waitFor();
  const listed = await list;
  assert.equal(listed.status(), 200);
  let batch = await listed.json();
  let saved;
  if (live) {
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
  const existing = page
    .locator('button[title="' + topics[index] + '"][aria-label*="Status:"]')
    .first();
  await page.getByLabel("Target length").selectOption("30");
  if (recovery) {
    assert.ok(saved.canResume);
    await existing.click();
    await button("Resume").waitFor();
  } else if (!replay) {
    if (live && index === 0) await button("Why the sky is blue").click();
    else await page.locator("textarea").fill(topics[index]);
  }
  const run = { mode: replay ? "saved" : recovery ? "resumed" : "fresh" };
  report.lessons.push(run);
  let id;
  let start;
  const observe = async (r) => {
    const path = new URL(r.url()).pathname;
    if (!r.ok()) return;
    const elapsed = Date.now() - start;
    if (path.endsWith(".m3u8")) run.playlistMs ??= elapsed;
    if (path.endsWith(".ts")) run.firstSegmentMs ??= elapsed;
    if (/^\/v1\/jobs\/[\w-]+$/.test(path) && r.request().method() === "GET") {
      const row = await r.json().catch(() => null);
      if (!row) return;
      if (row.status === "complete") run.completeMs ??= elapsed;
      if (row.status === "failed") run.failure = row.error;
      if (row.totalSeconds) run.seconds = row.totalSeconds;
      run.segments = row.segments.length;
    }
  };
  page.on("response", observe);
  step = "submit-" + index;
  if (replay) {
    start = Date.now();
    await existing.click();
    await page.locator("video").evaluate((v) => v.play());
    id = saved.id;
    run.seconds = saved.totalSeconds;
    run.segments = saved.segments.length;
  } else {
    const submit = page.waitForResponse((r) =>
      recovery
        ? r.url().endsWith("/resume")
        : r.url() === base + "/v1/jobs/generate",
    );
    start = Date.now();
    await button(recovery ? "Resume" : "Generate video").click();
    const accepted = await submit;
    run.acceptedMs = Date.now() - start;
    assert.equal(accepted.status(), 202);
    if (!recovery) {
      const body = accepted.request().postDataJSON();
      assert.equal(body.seconds, 30);
      assert.equal(body.topic, topics[index]);
      assert.equal(body.quality, live ? "high" : "medium");
      assert.equal(body.pace, live ? "normal" : "slow");
    }
    id = (await accepted.json()).id;
    assert.match(id, /^[a-zA-Z0-9_-]+$/);
    await page.getByLabel("Video progress").waitFor();
    await screenshot("generating-" + index);
  }
  step = "play-" + index;
  await page.waitForFunction(
    () =>
      window.chalkBenchmark.playing ||
      document.body.innerText.includes("Generation stopped") ||
      document.body.innerText.includes("Retry playback") ||
      document.body.innerText.includes("Play with sound"),
    undefined,
    { timeout: 300000 },
  );
  await write();
  if (await button("Play with sound").isVisible()) {
    run.manual = true;
    await button("Play with sound").click();
  }
  assert.equal(await page.getByText("Generation stopped").count(), 0);
  assert.equal(await button("Retry playback").count(), 0);
  await page.waitForFunction(
    () => document.querySelector("video")?.currentTime >= 4,
    undefined,
    { timeout: 30000 },
  );
  await screenshot("playing-" + index);
  await page.waitForFunction(() => window.chalkBenchmark.ended, undefined, {
    timeout: 100000,
  });
  await page.getByRole("link", { name: "Download MP4" }).waitFor();
  await screenshot("finished-" + index);
  const stats = await page.evaluate(() => window.chalkBenchmark);
  run.playingMs = stats.playing - start;
  run.endedMs = stats.ended - start;
  delete stats.playing;
  delete stats.ended;
  Object.assign(run, stats);
  page.off("response", observe);
  await write();
  console.log(JSON.stringify(run));
  assert.equal(run.maxPlayers, 1);
  assert.equal(run.audioDecoded, true);
  assert.equal(run.muted, false);
  assert.equal(run.resets, 0);
  assert.ok(
    run.frames > 0 && (replay || (run.firstSegmentMs && run.completeMs)),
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
  await page.getByText("No chats yet. Start one above.").waitFor();
  assert.equal((await page.request.get(items[0].url)).status(), 404);
  assert.equal(await page.getByLabel("Target length").inputValue(), "60");
}
try {
  await setup();
  const items = [];
  for (let i = 0; i < 2; i++) items.push(await lesson(i));
  await gallery(items);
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
      .filter((x) => x.includes("studio.mjs:"))
      .map((x) => x.split("studio.mjs:").at(-1)),
  );
} finally {
  await write();
  await browser.close();
}
