// npm run build && node scripts/region-chrome.mjs 1 2 4 5 6 7
// Offline replay, never a provider benchmark. Serve the compiled Studio, its
// unmodified HLS player and actual encoded scenes on an isolated loopback port.
// Each media/<id>/timeline.json gives publishedMs per segment, readyMs (worker
// clearance) and completeMs, all relative to the simulated submission.
import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { chromium } from "playwright";
import { observeMedia } from "./media-events.mjs";

const studio = new URL("../studio/dist/", import.meta.url);
const settings = {
  model: "replay", seconds: 60, language: "en-IN", voice: "tutor",
  quality: "high", pace: "normal",
};
const session = {
  user: { id: "student", display_name: "Student" },
  settings: { ...settings, revision: 0 },
  config: {
    generation_enabled: true, tutor_enabled: false,
    default_model: settings.model, models: [{ id: settings.model, name: "Replay" }],
    languages: [{ code: "en-IN", name: "English", native_name: "English", default_voice: "tutor" }],
    voices: [{ id: "tutor", name: "Tutor", language: "en-IN" }],
    qualities: ["high"], paces: ["normal"], durations: [60],
  },
};

const staticTypes = {
  html: "text/html", js: "text/javascript", mjs: "text/javascript",
  css: "text/css", woff2: "font/woff2", svg: "image/svg+xml", png: "image/png",
};

async function source(dir) {
  const text = await readFile(new URL("index.m3u8", dir), "utf8");
  const timeline = JSON.parse(await readFile(new URL("timeline.json", dir), "utf8"));
  const replay = JSON.parse(await readFile(new URL("replay.json", dir), "utf8"));
  const { publishedMs, readyMs, completeMs } = timeline;
  assert.ok(replay.scenes.length && replay.scenes.every(s =>
    s.source === "production-renderer" && s.pixel_identity && s.timeline_verified),
    "All scenes must have been rendered from verified original boards");
  assert.equal(replay.scenes.reduce((sum, s) => sum + s.segments, 0), publishedMs.length);
  // Continuous transport stream from IncrementalSceneStream. No separate init,
  // key or discontinuity tags may be discarded when growing the manifest.
  const media = text.trim().split(/\r?\n/);
  const first = media.findIndex(line => line.startsWith("#EXTINF:"));
  assert.ok(first > 0 && media.includes("#EXT-X-PLAYLIST-TYPE:EVENT"));
  assert.equal(media.pop(), "#EXT-X-ENDLIST");
  const fragments = media.splice(first);
  assert.equal(fragments.length, 2 * publishedMs.length);
  const segments = publishedMs.map((at, i) => {
    assert.ok(Number.isFinite(at) && at >= (publishedMs[i - 1] ?? 0));
    const seconds = Number(/^#EXTINF:([\d.]+),/.exec(fragments[2 * i])?.[1]);
    assert.ok(seconds > 0);
    const path = fragments[2 * i + 1];
    assert.match(path, /^(?:[\w-]+\/)*[\w.-]+\.ts$/);
    return { seconds, path };
  });
  assert.ok(Number.isFinite(readyMs) && readyMs >= 0 && readyMs <= completeMs);
  assert.ok(Number.isFinite(completeMs) && completeMs >= publishedMs.at(-1));
  const files = await Promise.all(segments.map(({ path }) => readFile(new URL(path, dir))));
  return {
    timeline, segments, files, audio: replay.audio,
    manifest(count, done) {
      const lines = media.concat(fragments.slice(0, 2 * count));
      if (done) lines.push("#EXT-X-ENDLIST");
      return lines.join("\n") + "\n";
    },
  };
}

async function replay(browser, id) {
  const dir = new URL("../.local/regions/media/" + id + "/", import.meta.url);
  const { timeline, segments, files, audio, manifest } = await source(dir);
  const { publishedMs, readyMs, completeMs } = timeline;
  const totalSeconds = segments.reduce((sum, s) => sum + s.seconds, 0);
  const report = {
    mode: "offline HLS schedule replay", browser: browser.version(), id,
    timeline, audio, totalSeconds, errors: [], passed: false,
  };
  const topic = "Offline replay " + id;
  let start;
  const server = createServer(async (req, res) => {
    const reply = (type, body, status = 200) => {
      res.writeHead(status, { "Content-Type": type, "Cache-Control": "no-store" });
      res.end(body);
    };
    const json = (obj, status) => reply("application/json", JSON.stringify(obj), status);
    try {
      const path = req.url.split("?")[0];
      if (req.method === "POST") {
        assert.equal(path, "/v1/jobs/generate");
        assert.equal(start, undefined, "Duplicate submission");
        start = Date.now();
        return json({ id, status: "queued" }, 202);
      }
      assert.equal(req.method, "GET");
      if (path === "/v1/auth/config") return json({ mode: "local" });
      if (path === "/v1/session") return json(session);
      if (path === "/" || /^\/(?:assets\/)?[\w.-]+$/.test(path)) {
        const name = path === "/" ? "index.html" : path.slice(1);
        const type = staticTypes[name.split(".").at(-1)];
        assert.ok(type);
        return reply(type, await readFile(new URL(name, studio)));
      }
      const now = Date.now();
      const elapsed = now - start;
      const count = publishedMs.filter(at => at <= elapsed).length;
      const done = elapsed >= completeMs;
      const job = {
        id, title: topic, status: done ? "complete" : "running", kind: "generate",
        attempt: 1, createdAt: start, updatedAt: now, totalSeconds,
        details: { ...settings, topic }, sceneEnds: timeline.sceneEnds ?? [],
        segments: segments.slice(0, count).map(s => s.seconds),
        assetsReady: done, provisional: !done, streamPlayable: elapsed >= readyMs,
      };
      if (path === "/v1/jobs") return json({ items: start ? [job] : [], cursor: null });
      const base = "/v1/jobs/" + id;
      if (path === base) return json(job);
      if (path === base + "/index.m3u8" && count)
        return reply("application/vnd.apple.mpegurl", manifest(count, done));
      const i = segments.findIndex(s => path === base + "/" + s.path);
      assert.ok(i >= 0 && i < count, "Unexpected or unpublished media request");
      return reply("video/mp2t", files[i]);
    } catch (e) {
      report.errors.push(e.message);
      json({}, 404);
    }
  });
  const page = await browser.newPage({ serviceWorkers: "block" });
  try {
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const origin = "http://127.0.0.1:" + server.address().port;
    page.on("pageerror", e => report.errors.push(e.message));
    await page.addInitScript(() => {
      performance.setResourceTimingBufferSize(2048);
      document.addEventListener("playing", event => {
        const video = event.target;
        if (video instanceof HTMLVideoElement)
          video.requestVideoFrameCallback(() => performance.mark("chalk.stream.frame"));
      }, { once: true, capture: true });
    });
    await page.addInitScript(observeMedia);
    await page.goto(origin);
    await page.locator("textarea").fill(topic);
    await page.getByRole("button", { name: "Generate video", exact: true }).click();
    await page.waitForFunction(() => window.chalkBenchmark.ended || window.chalkBenchmark.error ||
      document.querySelector('[role="status"]')?.textContent?.includes("Retry playback"),
      null, { timeout: completeMs + totalSeconds * 1000 + 20000 });
    Object.assign(report, await page.evaluate(() => {
      const generated = performance.getEntriesByName("chalk-generate")[0].startTime;
      const marks = performance.getEntriesByType("mark").filter(m => m.name.startsWith("chalk.stream."));
      const media = performance.getEntriesByType("resource").filter(r => r.name.endsWith(".ts"));
      const transferMs = media.reduce((t, r) => t + r.duration, 0);
      const bytes = media.reduce((n, r) => n + r.encodedBodySize, 0);
      return {
        stats: window.chalkBenchmark,
        streamMarksMs: Object.fromEntries(marks.map(m => [
          m.name.slice("chalk.stream.".length), Math.round(m.startTime - generated),
        ])),
        transfers: media.length, uniqueSegments: new Set(media.map(r => r.name)).size,
        bytes, transferMs,
        loopbackMbps: transferMs > 0 ? bytes * 8 / transferMs / 1000 : null,
      };
    }));
    const { stats, streamMarksMs: marks } = report;
    report.progressive = stats.playing < start + completeMs;
    report.under40s = marks.playing < 40000;
    report.smoothProgressiveUnder40s = false;
    assert.deepEqual(report.errors, []);
    assert.ok(stats.ended && !stats.error && !stats.muted && stats.audioDecoded);
    assert.ok(marks.published <= marks.manifest && marks.manifest <= marks.playing);
    assert.ok(marks.ready <= marks.play && marks.buffered <= marks.play && marks.play <= marks.playing);
    assert.ok(marks.playing <= marks.frame);
    assert.ok(stats.startSeconds < 0.1 && Math.abs(stats.position - totalSeconds) < 0.25);
    assert.deepEqual([stats.width, stats.height], [1920, 1080]);
    assert.deepEqual([stats.maxPlayers, stats.maxUnmutedPlaying, stats.resets], [1, 1, 0]);
    assert.deepEqual(stats.waitsMs, []);
    assert.equal(report.uniqueSegments, segments.length);
    assert.ok(report.bytes > 0);
    report.passed = true;
    report.smoothProgressiveUnder40s = report.progressive && report.under40s;
  } catch (e) {
    report.errors.push(e.message);
    report.stats ??= await page.evaluate(() => window.chalkBenchmark).catch(() => null);
    process.exitCode = 1;
  } finally {
    await page.close();
    server.close();
    server.closeAllConnections();
    await writeFile(new URL("chrome.json", dir), JSON.stringify(report, null, 2) + "\n");
    console.log(JSON.stringify(report));
  }
}

const ids = process.argv.slice(2);
assert.ok(ids.length && ids.every(x => /^\d+$/.test(x)) && new Set(ids).size === ids.length,
  "Pass one or more distinct numeric lesson IDs");
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  for (let i = 0; i < ids.length; i += 2)
    await Promise.all(ids.slice(i, i + 2).map(id => replay(browser, id)));
} finally {
  await browser.close();
}
