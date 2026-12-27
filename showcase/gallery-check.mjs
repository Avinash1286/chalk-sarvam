// Exercise the built gallery or its HTTPS production origin in signed-out Chrome.
import assert from "node:assert/strict";
import { join } from "node:path";
import { parseArgs } from "node:util";
import { chromium } from "playwright";
import { preview } from "vite";
import { observeMedia } from "../scripts/media-events.mjs";

const { positionals, values } = parseArgs({
  options: { screenshots: { type: "boolean" } },
  allowPositionals: true,
});
assert(positionals.length <= 1, "Expected one optional production origin");
const target = positionals.length ? new URL(positionals[0]) : null;
if (target) {
  assert.equal(target.protocol, "https:");
  assert.equal(target.href, target.origin + "/");
}

const server = target
  ? null
  : await preview({
      configFile: false,
      envDir: false,
      publicDir: false,
      root: import.meta.dirname,
      build: { outDir: "gallery-dist" },
      preview: { host: "127.0.0.1", port: 0, strictPort: true },
    });
const baseURL =
  target?.origin ?? "http://127.0.0.1:" + server.httpServer.address().port;
const errors = [];

async function gallery(page, lessons, width) {
  await page.getByRole("heading", { name: "Gallery", exact: true }).waitFor();
  const cards = page.locator("a[data-lesson]:visible");
  await cards.first().waitFor();
  assert.equal(await cards.count(), lessons.length);
  const hrefs = await cards.evaluateAll((links) =>
    links.map((link) => link.pathname),
  );
  assert.deepEqual(
    hrefs.sort(),
    lessons.map((l) => "/lesson/" + l.slug).sort(),
  );
  await checkLayout(page, "gallery", width);

  const search = page.getByRole("searchbox", { name: "Search lessons" });
  await search.fill("zz-no-matching-lesson-zz");
  await cards.first().waitFor({ state: "hidden" });
  await search.fill(lessons[0].title);
  await cards.first().waitFor();
  assert.equal(await cards.count(), 1);
  await search.fill("");
  const filter = page.getByLabel("Filter by language");
  const all = await filter.inputValue();
  const language = lessons.find(
    (l) => l.language !== lessons[0].language,
  ).language;
  await filter.selectOption(language);
  const matches = lessons.filter((l) => l.language === language);
  assert.equal(await cards.count(), matches.length);
  for (const lesson of matches) await card(page, lesson).waitFor();
  await filter.selectOption(all);
  assert.equal(await cards.count(), lessons.length);
}

function card(page, lesson) {
  return page.locator('a[data-lesson][href="/lesson/' + lesson.slug + '"]');
}

async function checkLayout(page, view, width) {
  assert(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
    view + " overflows at " + width + "px",
  );
  if (values.screenshots) {
    await page.screenshot({
      path: join(import.meta.dirname, ".checks", view + "-" + width + ".png"),
      animations: "disabled",
      fullPage: true,
    });
  }
}

async function checkToast(page, width) {
  const prompt = page.getByLabel("Ask a question");
  const button = (name) => page.getByRole("button", { name, exact: true });
  const toast = page.getByRole("status").filter({
    hasText: "Video generation is currently unavailable to the public",
  });
  for (const action of ["Generate video", "Enter", "Voice input"]) {
    await prompt.fill("How does a rainbow form?");
    if (action === "Enter") await prompt.press("Enter");
    else await button(action).click();
    await toast.waitFor();
    assert.equal(await toast.count(), 1);
    if (action === "Generate video") await checkLayout(page, "toast", width);
    await toast.getByText("Explore Gallery", { exact: true }).click();
    await toast.waitFor({ state: "hidden" });
    await page.locator("a[data-lesson]").first().waitFor();
  }
}

async function checkLesson(page, lesson, width, complete) {
  // Verify both client-side navigation and a cold, shareable deep link.
  await card(page, lesson).press("Enter");
  await page.waitForURL("/lesson/" + lesson.slug);
  await page.reload();
  const video = page.locator("video[controls]");
  await video.waitFor();
  if (lesson.captioned) {
    await page.getByText("Transcript", { exact: true }).waitFor();
    await page.waitForFunction(
      () =>
        document.querySelector("video[controls]").textTracks[0].cues?.length >
        0,
    );
  }
  const download = await page.locator("a[download]").getAttribute("href");
  const url = new URL(download, baseURL);
  assert.equal(url.origin, baseURL);
  assert.equal(url.pathname, "/media/" + lesson.slug + ".mp4");
  const range = await page.request.get(url.href, {
    headers: { Range: "bytes=0-15" },
    maxRedirects: 0,
  });
  assert.equal(range.status(), 206);
  assert.match(range.headers()["content-range"], /^bytes 0-15\/\d+$/);
  assert.equal((await range.body()).length, 16);
  await range.dispose();

  if (await video.evaluate((v) => v.paused)) await video.click();
  await page.waitForFunction(() => {
    const v = document.querySelector("video[controls]");
    return v.currentTime >= 2 && v.webkitAudioDecodedByteCount > 0;
  });
  const stats = await video.evaluate((v) => ({
    width: v.videoWidth,
    height: v.videoHeight,
    audible: !v.muted && v.volume > 0,
    duration: v.duration,
  }));
  assert.equal(stats.width, 1920);
  assert.equal(stats.height, 1080);
  assert(stats.audible && Math.abs(stats.duration - lesson.seconds) <= 1);
  if (complete || width < 500) await checkLayout(page, "lesson", width);
  if (complete) {
    await page.waitForFunction(() => window.chalkBenchmark.ended, null, {
      timeout: (lesson.seconds + 20) * 1000,
    });
    const { waitsMs, resets, dropped, maxPlayers } = await page.evaluate(
      () => window.chalkBenchmark,
    );
    assert.equal(resets, 0);
    assert.equal(maxPlayers, 1);
    console.log("Full playback", lesson.slug, stats.duration, "seconds", {
      waitsMs,
      resets,
      dropped,
    });
  }
  await video.evaluate((v) => {
    v.pause();
    v.currentTime = v.duration / 2;
  });
  await page.waitForFunction(() => {
    const v = document.querySelector("video[controls]");
    return (
      !v.seeking &&
      v.readyState >= 2 &&
      Math.abs(v.currentTime - v.duration / 2) < 0.2
    );
  });
  if (lesson.captioned) {
    await page.locator("summary").click();
    await page.locator(".transcript button").first().click();
    await page.waitForFunction(() => {
      const v = document.querySelector("video[controls]");
      return (
        !v.paused &&
        !v.seeking &&
        Math.abs(v.currentTime - v.textTracks[0].cues[0].startTime) < 1.5
      );
    });
  }
  await page.goBack();
  await card(page, lesson).waitFor();
  assert(
    await page
      .locator("video")
      .evaluateAll((players) => players.every((v) => v.paused || v.muted)),
  );
  console.log(
    width + "px",
    lesson.slug,
    "1080p, decoded audio, seek, range and back passed",
  );
}

let browser;
try {
  browser = await chromium.launch({
    channel: "chrome",
    headless: true,
    ignoreDefaultArgs: ["--mute-audio"],
  });
  const context = await browser.newContext({
    baseURL,
    serviceWorkers: "block",
  });
  await context.route("**/*", (route) => {
    const req = route.request();
    const { origin, pathname } = new URL(req.url());
    const asset = /\.(css|js|svg|png|jpg|webp|ico|woff2?|vtt|mp4)$/i.test(
      pathname,
    );
    const allowed =
      asset ||
      pathname === "/media/catalog.json" ||
      pathname === "/" ||
      /^\/lesson\/[\w-]+$/.test(pathname);
    if (origin === baseURL && req.method() === "GET" && allowed)
      return route.continue();
    errors.push("Unexpected " + req.method() + " " + pathname);
    return route.abort();
  });
  await context.routeWebSocket("**/*", (socket) => {
    errors.push("Unexpected WebSocket");
    return socket.close();
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (
      message.type() === "error" &&
      message.text().includes("Content Security Policy")
    )
      errors.push("Blocked by Content Security Policy");
  });
  page.on("response", (response) => {
    if (response.status() >= 400)
      errors.push(response.status() + " " + new URL(response.url()).pathname);
  });
  await page.exposeFunction("unexpectedMic", () =>
    errors.push("Unexpected microphone request"),
  );
  await page.addInitScript(() => {
    if (navigator.mediaDevices) {
      navigator.mediaDevices.getUserMedia = async () => {
        await window.unexpectedMic();
        throw new Error("Microphone blocked by public gallery test");
      };
    }
  });
  await page.addInitScript(observeMedia);
  const manifest = await page.request.get("/media/catalog.json", {
    maxRedirects: 0,
  });
  assert.equal(manifest.status(), 200);
  const lessons = await manifest.json();
  assert(
    lessons.length > 1 &&
      lessons.every(
        (lesson) => /^[\w-]+$/.test(lesson.slug) && lesson.seconds > 0,
      ),
  );
  // A median-duration sample exercises the end of playback without favoring excerpts.
  const sample = lessons.toSorted((a, b) => a.seconds - b.seconds)[
    Math.floor(lessons.length / 2)
  ];
  console.log("Chrome", browser.version(), baseURL, lessons.length, "lessons");
  for (const width of [1440, 375, 320]) {
    await page.setViewportSize({ width, height: width < 500 ? 740 : 900 });
    await page.goto("/");
    await gallery(page, lessons, width);
    await checkToast(page, width);
    const openMenu = async () => {
      if (width < 880)
        await page.getByRole("button", { name: "Open navigation" }).click();
    };
    await openMenu();
    await page.getByRole("link", { name: "New chat" }).click();
    await page.getByLabel("Ask a question").fill("Explain a prism");
    await page.getByRole("button", { name: "Generate video" }).click();
    await page.getByRole("status").getByText("Explore Gallery").click();
    await openMenu();
    await page.getByRole("button", { name: "About Chalk AI" }).click();
    await page.getByRole("dialog", { name: "About Chalk AI" }).waitFor();
    await page.keyboard.press("Escape");
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    assert.deepEqual(errors, []);
    for (const lesson of width === 1440 ? lessons : lessons.slice(0, 1)) {
      await checkLesson(
        page,
        lesson,
        width,
        width === 1440 && lesson === sample,
      );
    }
    assert.deepEqual(errors, []);
  }
  console.log(
    "Gallery passed. No backend, external requests or microphone access.",
  );
} finally {
  await browser?.close();
  await server?.close();
}
