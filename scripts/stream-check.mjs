// Optional one-lesson benchmark against an already running local Studio.
// It shares Studio's real login, submit, media observer and MP4 checks.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";

export function streamOptions(args, env) {
  if (!args.length) return null;
  assert.ok(
    args[0] === "--stream-benchmark" &&
      args[1] === "--live" &&
      (args.length === 2 || (args.length === 3 && args[2] === "--screenshots")),
    "Use --stream-benchmark --live [--screenshots] for one authorized generation.",
  );
  assert.ok(
    /^http:\/\/127\.0\.0\.1:[0-9]{1,5}$/.test(env.CHECK_ORIGIN),
    "Loopback Studio required.",
  );
  assert.ok(
    /^[a-z0-9][a-z0-9_-]{0,47}$/.test(env.CHECK_RUN ?? ""),
    "Expected a new CHECK_RUN slug.",
  );
  assert.ok(env.CHECK_PASSWORD, "Expected local CHECK_PASSWORD.");
  let topics;
  try {
    topics = JSON.parse(env.CHECK_TOPICS);
  } catch {
    throw new Error("CHECK_TOPICS must contain one JSON string in an array.");
  }
  assert.ok(
    Array.isArray(topics) &&
      topics.length === 1 &&
      typeof topics[0] === "string" &&
      topics[0].trim(),
    "Expected exactly one topic.",
  );
  return {
    topics: [topics[0].trim().normalize()],
    username: env.CHECK_USERNAME || "Student",
    model: "inkling-2-small",
    screenshots: args.includes("--screenshots"),
    dir: fileURLToPath(
      new URL("../.local/stream-checks/" + env.CHECK_RUN, import.meta.url),
    ),
  };
}

export async function reserveRun(dir) {
  // Claim before login and never reuse an attempt after an uncertain submission.
  await mkdir(
    fileURLToPath(new URL("../.local/stream-checks/", import.meta.url)),
    { recursive: true },
  );
  await mkdir(dir).catch(() => {
    throw new Error(
      "Run unavailable. Review the last attempt before using a new CHECK_RUN.",
    );
  });
}

export function matchesRequest(options, body) {
  return (
    body?.topic === options.topics[0] &&
    body.model === options.model &&
    body.seconds === 60 &&
    body.language === "en-IN" &&
    body.quality === "high" &&
    body.pace === "normal" &&
    !body.study
  );
}

// Seek the verified download only after the full uninterrupted HLS run.
// Use isolated video-only screenshots, without an account name or chat history.
export async function captureFrames(context, movie, sceneEnds, dir) {
  assert.ok(sceneEnds?.length);
  const page = await context.newPage();
  try {
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.route("**/*", (route) =>
      route.request().url() === movie ? route.continue() : route.abort(),
    );
    await page.goto(movie, { waitUntil: "domcontentloaded" });
    const video = page.locator("video");
    await video.evaluate((v) => {
      v.pause();
      v.controls = false;
      v.style.cssText = "position:fixed;inset:0;width:100%;height:100%";
    });
    await page.waitForFunction(
      () => document.querySelector("video").readyState >= 1,
    );
    for (const [i, end] of sceneEnds.entries()) {
      await video.evaluate(
        (v, t) => {
          v.currentTime = t;
        },
        Math.max(0, end - 0.3),
      );
      await page.waitForFunction(() => {
        const v = document.querySelector("video");
        return !v.seeking && v.readyState >= 2 && v.videoWidth > 0;
      });
      await video.screenshot({ path: dir + "/scene-" + (i + 1) + ".png" });
    }
  } finally {
    await page.close();
  }
}
