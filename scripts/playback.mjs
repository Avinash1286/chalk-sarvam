// Node 24. Run from the repository root with an exported private lesson ZIP.
import { randomUUID } from "node:crypto";
import { existsSync, openAsBlob } from "node:fs";
import { mkdir } from "node:fs/promises";
import { setTimeout as sleep } from "node:timers/promises";
import { chromium } from "playwright";

const report = { ok: false, timingsMs: {}, status: [], waitsMs: [] };
const times = report.timingsMs;
let browser;
let step = "configuration";

// Only controlled error codes go to stdout. Browser errors may contain a ticket.
class CheckFailed extends Error {}
function check(value, code) {
  if (!value) throw new CheckFailed(code);
}

function observeMedia() {
  const stats = { waitsMs: [], maxPlayers: 0, muted: false, resets: 0 };
  window.chalkBenchmark = stats;
  let waitingSince;
  let previous = 0;
  const record = event => {
    const v = event.target;
    if (!(v instanceof HTMLVideoElement)) return;
    const now = Date.now();
    stats.maxPlayers = Math.max(stats.maxPlayers, document.querySelectorAll("video").length);
    if (event.type === "error") stats.error = true;
    if (event.type === "playing" && !stats.playing) {
      stats.playing = now;
      stats.startSeconds = v.currentTime;
    }
    if (!stats.playing) return;
    stats.muted ||= v.muted || v.volume === 0;
    if (event.type === "waiting" && !v.paused && !v.seeking) waitingSince ??= now;
    if (waitingSince && ["playing", "ended"].includes(event.type)) {
      stats.waitsMs.push(now - waitingSince);
      waitingSince = undefined;
    }
    if (v.currentTime < previous - 0.25) stats.resets++;
    previous = v.currentTime;
    stats.position = previous;
    if (event.type === "ended") {
      stats.ended = now;
      stats.audioDecoded = v.webkitAudioDecodedByteCount > 0;
      const quality = v.getVideoPlaybackQuality();
      stats.frames = quality.totalVideoFrames;
      stats.dropped = quality.droppedVideoFrames;
    }
  };
  for (const name of ["playing", "waiting", "timeupdate", "volumechange", "error", "ended"]) {
    document.addEventListener(name, record, true);
  }
}

async function benchmark() {
  const [zip] = process.argv.slice(2);
  check(process.argv.length === 3 && zip?.endsWith(".zip"), "expected_private_zip");
  if (existsSync(".env.stage4")) process.loadEnvFile(".env.stage4");
  const token = process.env.CHALK_API_TOKEN;
  check(token, "missing_api_token");
  const base = new URL(process.env.CHALK_API_URL || "http://127.0.0.1:8793");
  check(["localhost", "127.0.0.1", "[::1]"].includes(base.hostname) &&
    ["http:", "https:"].includes(base.protocol) && base.href === base.origin + "/",
    "expected_loopback_origin");
  const bundle = await openAsBlob(zip, { type: "application/zip" });
  async function api(path, method = "GET", body) {
    const headers = { Authorization: "Bearer " + token };
    if (body) headers["Idempotency-Key"] = randomUUID();
    const response = await fetch(new URL(path, base), {
      method, body, headers, redirect: "error", signal: AbortSignal.timeout(60_000),
    });
    check(response.ok, "api_http_" + response.status);
    return response.json();
  }

  step = "launch";
  browser = await chromium.launch({ channel: "chrome", headless: true, ignoreDefaultArgs: ["--mute-audio"] });
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, serviceWorkers: "block" });
  page.on("pageerror", error => { report.pageError = error.name; });
  await page.addInitScript(observeMedia);
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    return url.origin === base.origin ? route.continue() : route.abort();
  });
  page.on("response", response => {
    if (!response.ok()) return;
    const path = new URL(response.url()).pathname;
    if (path.endsWith(".m3u8")) times.playlist ??= Date.now() - start;
    if (path.endsWith(".ts")) times.firstSegmentResponse ??= Date.now() - start;
  });

  step = "submit";
  const start = Date.now();
  const submitted = await api("/v1/jobs/render", "POST", bundle);
  times.accepted = Date.now() - start;
  check(typeof submitted.id === "string" && /^[\w-]+$/.test(submitted.id), "invalid_job");
  const job = "/v1/jobs/" + submitted.id;
  step = "ticket";
  const ticket = await api(job + "/tickets", "POST");
  const entry = new URL(ticket.path, base);
  check(ticket.path?.startsWith("/") && entry.origin === base.origin, "invalid_player_path");
  step = "navigate";
  const landing = await page.goto(entry.href, { waitUntil: "domcontentloaded" });
  check(landing?.ok(), "player_http_failure");
  times.page = Date.now() - start;
  step = "playback";
  let media;
  report.manualPlay = false;
  report.playedBeforeComplete = false;
  let nextSample = 0;
  while (Date.now() - start < 720_000) {
    media = await page.evaluate(() => ({
      ...window.chalkBenchmark,
      realTime: document.querySelector("video")?.currentTime,
      duration: document.querySelector("video")?.duration,
      readyState: document.querySelector("video")?.readyState,
      paused: document.querySelector("video")?.paused,
      buffered: Array.from({length:document.querySelector("video").buffered.length},(_,i)=>document.querySelector("video").buffered.end(i)),
      blocked: document.querySelector("#play")?.hidden === false,
      failed: document.querySelector("#status")?.dataset.state === "error",
    }));
    check(!media.error && !media.failed, "player_failed");
    if (media.playing) times.playing = media.playing - start;
    if (media.ended) times.ended = media.ended - start;
    if (media.blocked && !report.manualPlay && !media.playing) {
      await page.locator("#play").click({ timeout: 3000 });
      report.manualPlay = true;
    }
    if (times.complete === undefined) {
      const state = await api(job);
      const ms = Date.now() - start;
      check(["queued", "running", "complete", "failed", "cancelled"].includes(state.status), "unknown_status");
      if (report.status.at(-1)?.state !== state.status) report.status.push({ state: state.status, ms });
      check(!["failed", "cancelled"].includes(state.status), "job_" + state.status);
      if (state.segments.length) times.firstSegmentPublished ??= ms;
      // Observe a still-running job *after* a real playing event. Comparing
      // timestamps with a later completion poll alone would overstate this.
      if (media.playing && state.status === "running") report.playedBeforeComplete = true;
      if (state.status === "complete") {
        times.complete = ms;
        report.totalSeconds = state.totalSeconds;
        report.segments = state.segments.length;
        report.attempt = state.attempt;
      }
    }
    if (media.ended && times.complete !== undefined) break;
    if (Date.now() >= nextSample) {
      nextSample = Date.now()+5000;
      if (process.env.CHALK_TRACE === "1") console.error(JSON.stringify({ms:Date.now()-start,times,media,pageError:report.pageError}));
    }
    check(!report.pageError,"player_script_error");
    check(!times.complete || Date.now()-start-times.complete<(report.totalSeconds+25)*1000,"playback_timeout");
    await sleep(!media.playing ? 150 : times.complete === undefined ? 500 : 1000);
  }
  check(media?.ended && times.complete !== undefined, "playback_timeout");
  Object.assign(report, {
    startSeconds: media.startSeconds, endSeconds: media.position,
    players: media.maxPlayers, muted: media.muted, audioDecoded: media.audioDecoded,
    resets: media.resets, frames: media.frames, droppedFrames: media.dropped,
    waitsMs: media.waitsMs, stallsOver250ms: media.waitsMs.filter(ms => ms > 250).length,
  });
  if (process.env.CHALK_SCREENSHOT === "1") {
    await mkdir("outputs", { recursive: true });
    await page.locator("#lesson").screenshot({ path: "outputs/playback-end.png" });
  }
  step = "download";
  const range = await page.request.get(new URL(job + "/lesson.mp4", base).href, {
    headers: { Range: "bytes=0-31" }, maxRedirects: 0,
  });
  report.mp4Range = range.status() === 206 && /^bytes 0-31\/\d+$/.test(range.headers()["content-range"])
    && (await range.body()).length === 32;
  await range.dispose();
  check(report.mp4Range, "invalid_mp4_range");
  step = "verify";
  check(times.playlist <= times.playing && times.firstSegmentResponse <= times.playing, "no_hls_start");
  check(report.playedBeforeComplete, "late_start");
  check(media.startSeconds < 0.5 && media.resets === 0, "timeline_discontinuity");
  check(media.maxPlayers === 1 && !media.muted && media.audioDecoded, "audio_or_player_count");
  check(media.frames > 0 && Math.abs(media.position - report.totalSeconds) < 0.5, "incomplete_playback");
  check(!report.stallsOver250ms, "buffering");
  report.ok = true;
}

try {
  await benchmark();
} catch (error) {
  report.failure = error instanceof CheckFailed ? error.message : step;
  process.exitCode = 1;
} finally {
  await browser?.close().catch(() => {});
  console.log(JSON.stringify(report));
}
