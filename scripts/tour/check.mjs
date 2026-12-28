import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chromium } from "playwright";
import { preview } from "vite";
import { resolve } from "node:path";
import { observeMedia } from "../media-events.mjs";
import { reels } from "./story.mjs";

const src = "showcase/gallery-dist/media/neurons.mp4";
const out = "outputs/jury28/";
const hz = 16000;
function decode(file) {
  const wav = execFileSync(
    "ffmpeg",
    [
      "-hide_banner",
      "-loglevel",
      "error",
      "-xerror",
      "-threads",
      "1",
      "-vn",
      "-i",
      file,
      "-ac",
      "1",
      "-ar",
      String(hz),
      "-f",
      "s16le",
      "pipe:1",
    ],
    { maxBuffer: 8 * 1024 * 1024 },
  );
  return new Int16Array(wav.buffer, wav.byteOffset, wav.byteLength / 2);
}
const raw = decode(src);
for (const { name, shots, seconds } of reels) {
  const lesson = decode(out + name + ".mp4");

  let maxGap = 0;
  const correlations = [],
    active = new Uint8Array(lesson.length);
  // Compare each spoken cut with the original at the planned time, allowing
  // 50 ms at either boundary for the edit fades and AAC transform.
  for (const [index, [start, seek]] of shots.entries()) {
    if (typeof seek !== "number") continue;
    const end = shots[index + 1]?.[0] ?? seconds;
    let dot = 0,
      x = 0,
      y = 0;
    const inAt = Math.round(start * hz);
    const real = Math.round(seek * hz);
    const n = Math.round((end - start) * hz);
    for (let i = 800; i < n - 800; i++) {
      const a = lesson[i + inAt],
        b = raw[i + real];
      dot += a * b;
      x += a * a;
      y += b * b;
    }
    const corr = dot / Math.sqrt(x * y);
    assert.ok(corr > 0.97, "Audio starts out of sync or changed: " + corr);
    correlations.push(corr);
    active.fill(1, Math.max(0, inAt - 1600), inAt + n + 1600);
  }
  for (let i = 0; i < lesson.length; i++) {
    if (!active[i]) maxGap = Math.max(maxGap, Math.abs(lesson[i]));
  }
  // Keep non-lesson sections quieter than −60 dBFS.
  assert.ok(maxGap < 33);
  console.log(name, seconds, "seconds", correlations, "silence peak", maxGap);
}

const server = await preview({
  configFile: false,
  envDir: false,
  publicDir: false,
  root: resolve("outputs"),
  build: { outDir: "jury28" },
  preview: { host: "127.0.0.1", port: 0, strictPort: true },
});
const origin = "http://127.0.0.1:" + server.httpServer.address().port;
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 960, height: 720 } });
  await page.addInitScript(observeMedia);
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    if (url.pathname === "/")
      return route.fulfill({
        contentType: "text/html",
        body: '<!doctype html><video controls style="width:960px;max-height:720px"></video>',
      });
    return route.continue();
  });
  console.log("Chrome", browser.version());
  for (const { name, width, seconds } of reels) {
    await page.goto(origin);
    await page.locator("video").evaluate((v, name) => {
      v.src = "/" + name + ".mp4";
      return v.play();
    }, name);
    await page.waitForFunction(
      () => window.chalkBenchmark.ended || window.chalkBenchmark.error,
      null,
      { timeout: seconds * 1000 + 15000 },
    );
    const stats = await page.evaluate(() => window.chalkBenchmark);
    console.log(name, stats);
    assert.ok(stats.ended && !stats.error && stats.audioDecoded);
    assert.ok(stats.width === width && stats.height === 1080);
    assert.ok(Math.abs(stats.position - seconds) < 0.04 && !stats.resets);
    assert.deepEqual(stats.waitsMs, []);
  }
} finally {
  await browser.close();
  await server.close();
}
