// npm run build && node studio/tests/canvasPractice.mjs
// Exercise compiled Studio and Chrome's real video/canvas path without a server,
// credentials, microphone or provider calls. FFmpeg must be on PATH.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const base = "https://studio.invalid";
const shots = new URL("../../outputs/tutor-ui/", import.meta.url);
const settings = {
  model: "inkling-2-small",
  seconds: 60,
  language: "en-IN",
  voice: "tutor",
  quality: "high",
  pace: "normal",
};
const session = {
  user: { id: "student", display_name: "Student" },
  settings: { ...settings, revision: 0 },
  config: {
    generation_enabled: false,
    tutor_enabled: true,
    default_model: settings.model,
    models: [
      { id: settings.model, name: "Inkling 2 Small", provider: "cerebras" },
    ],
    languages: [
      {
        code: "en-IN",
        name: "English",
        native_name: "English",
        default_voice: "tutor",
      },
    ],
    voices: [{ id: "tutor", name: "Tutor", language: "en-IN" }],
    qualities: ["high"],
    paces: ["normal"],
    durations: [60],
  },
};
const job = {
  id: "lesson",
  title: "How a network sees a cat",
  status: "complete",
  kind: "generate",
  details: { ...settings, topic: "How does a network recognize a cat?" },
  segments: [12],
  sceneEnds: [12],
  totalSeconds: 12,
  assetsReady: true,
  createdAt: 1,
  updatedAt: 1,
};
const labels = ["Cat photo", "Pixel patch", "Network"];
const history = [
  "A cat has pointed ears.",
  "Zoom in and the ear becomes a patch of pixels.",
  "The network combines neighboring pixel values.",
];
const cue = {
  title: job.title,
  tutor: true,
  language: settings.language,
  scene: 1,
  atMs: 9000,
  startMs: 8200,
  endMs: 11500,
  heading: "Pixels Become Clues",
  history,
  phrase: "A jump in brightness can reveal an edge.",
  regions: labels.flatMap((label, i) => {
    const x = 0.08 + i * 0.3;
    return [
      {
        id: "g" + i,
        kind: "graphic",
        label: history[i],
        box: [x, 0.23, x + (i === 0 ? 0.24 : 0.23), 0.67],
      },
      { id: "t" + i, kind: "text", label, box: [x, 0.74, x + 0.23, 0.84] },
    ];
  }),
};

// An original, high-contrast picture. Encode a held frame in memory so
// practice has to sample the actual decoded video, even on the mobile run.
async function makeClip(page) {
  const png = await page.evaluate(
    ({ labels, heading }) => {
      const c = document.createElement("canvas");
      c.width = 1000;
      c.height = 560;
      const ctx = c.getContext("2d");
      const ink = "#1a2340";
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.fillStyle = ctx.strokeStyle = ink;
      ctx.lineJoin = ctx.lineCap = "round";
      ctx.lineWidth = 5;
      ctx.font = "bold 39px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(heading, 500, 76);
      ctx.font = "bold 26px sans-serif";
      labels.forEach((text, i) => ctx.fillText(text, 195 + i * 300, 452));
      const cat = new Path2D(
        "M112 225 L111 151 L164 194 Q196 185 226 194 L281 151 L279 225 C363 390 27 390 112 225Z",
      );
      ctx.fillStyle = "#ffd090";
      ctx.fill(cat);
      ctx.stroke(cat);
      ctx.fillStyle = ink;
      for (const x of [156, 234]) ctx.fillRect(x - 5, 247, 10, 18);
      ctx.stroke(
        new Path2D(
          "M185 274 L195 281 L205 274Z M195 281 Q185 305 171 288 M195 281 Q205 305 220 288 M130 275 l-42 -6 M130 286 l-42 8 M260 275 l42 -6 M260 286 l42 8",
        ),
      );
      ctx.strokeStyle = "#7654de";
      for (const x of [329, 629])
        ctx.stroke(new Path2D("M" + x + " 251h35l-12 -12m12 12l-12 12"));
      for (let y = 0; y < 8; y++)
        for (let x = 0; x < 8; x++) {
          ctx.fillStyle = x <= y ? "#6849cb" : "#e6e1fb";
          ctx.fillRect(391 + x * 26, 147 + y * 26, 25, 25);
        }
      const nodes = [[170, 251, 332], [212, 290], [251]];
      ctx.lineWidth = 3;
      ctx.strokeStyle = ink;
      nodes.forEach((column, i) => {
        const x = 709 + i * 85;
        for (const y of column)
          for (const next of nodes[i + 1] || [])
            ctx.stroke(
              new Path2D("M" + x + " " + y + "L" + (x + 85) + " " + next),
            );
      });
      nodes.forEach((column, i) => {
        ctx.fillStyle = ["#92d4fc", "#cdc2ff", "#73debf"][i];
        for (const y of column) {
          ctx.beginPath();
          ctx.arc(709 + i * 85, y, 21, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
      });
      return c.toDataURL().split(",")[1];
    },
    { labels, heading: cue.heading },
  );
  const clip = spawnSync(
    "ffmpeg",
    [
      "-v",
      "error",
      "-f",
      "image2pipe",
      "-framerate",
      "5",
      "-i",
      "pipe:0",
      "-vf",
      "tpad=stop_mode=clone:stop_duration=12",
      "-t",
      "12",
      "-c:v",
      "libx264",
      "-bf",
      "0",
      "-pix_fmt",
      "yuv420p",
      "-g",
      "60",
      "-movflags",
      "+frag_keyframe+empty_moov+default_base_moof",
      "-f",
      "mp4",
      "pipe:1",
    ],
    { input: Buffer.from(png, "base64"), windowsHide: true },
  );
  if (clip.error) throw clip.error;
  assert.equal(clip.status, 0, clip.stderr.toString());
  return clip.stdout;
}

function videoResponse(route, clip) {
  const range = /^bytes=(\d+)-(\d*)$/u.exec(
    route.request().headers().range ?? "",
  );
  const start = range ? Number(range[1]) : 0;
  const end = range?.[2]
    ? Math.min(Number(range[2]), clip.length - 1)
    : clip.length - 1;
  const headers = { "Accept-Ranges": "bytes" };
  if (range)
    headers["Content-Range"] = "bytes " + start + "-" + end + "/" + clip.length;
  return route.fulfill({
    status: range ? 206 : 200,
    headers,
    contentType: "video/mp4",
    body: clip.subarray(start, end + 1),
  });
}

const answer = "The pixels are important because they show us the cat.";
const correction = "Look at the change in brightness between two pixels.";
const feedback = {
  strength: "You connected the photo to the pixels.",
  misconception: "",
  omission: correction,
  retry: "What changes at the edge of the ear?",
  source: { text: cue.phrase, scene: 1, atMs: cue.startMs, endMs: cue.endMs },
};
const events = [
  { type: "step", step: { heading: "Contrast", say: correction, draw: [] } },
  { type: "done", feedback },
];

async function exercise(browser, mobile) {
  const viewport = mobile
    ? { width: 390, height: 844 }
    : { width: 1365, height: 690 };
  const context = await browser.newContext({
    viewport,
    isMobile: mobile,
    hasTouch: mobile,
    serviceWorkers: "block",
  });
  context.setDefaultTimeout(10000);
  const page = await context.newPage();
  const errors = [],
    turns = [],
    moments = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await context.routeWebSocket("**/*", (socket) => {
    errors.push("Unexpected websocket");
    socket.close();
  });
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      window.micTried = true;
      throw Error("Microphone is disabled in this test");
    };
  });
  const clip = await makeClip(page);
  await context.route("**/*", (route) => {
    const req = route.request();
    const { origin, pathname, searchParams } = new URL(req.url());
    if (origin === base) {
      if (
        /^\/(assets\/[\w.-]+|whiteboard\/fonts\/[\w.-]+\/[\w.-]+|favicon\.svg|voice-capture\.js)?$/u.test(
          pathname,
        )
      ) {
        const file = pathname === "/" ? "/index.html" : pathname;
        return route.fulfill({
          path: fileURLToPath(new URL("../dist" + file, import.meta.url)),
        });
      }
      switch (req.method() + " " + pathname) {
        case "GET /v1/auth/config":
          return route.fulfill({ json: { mode: "local" } });
        case "GET /v1/session":
          return route.fulfill({ json: session });
        case "GET /v1/jobs":
          return route.fulfill({ json: { items: [job], cursor: null } });
        case "GET /v1/jobs/lesson/lesson.mp4":
          return videoResponse(route, clip);
        case "GET /v1/jobs/lesson/context":
          moments.push(Number(searchParams.get("atMs")));
          return route.fulfill({ json: cue });
        case "POST /v1/jobs/lesson/tutor":
          turns.push(req.postDataJSON());
          return route.fulfill({
            contentType: "application/x-ndjson",
            body: events.map((e) => JSON.stringify(e) + "\n").join(""),
          });
        case "POST /v1/jobs/lesson/revision":
          return route.fulfill({ json: { saved: true } });
      }
    }
    errors.push(req.method() + " " + origin + pathname);
    return route.abort();
  });

  const mode = mobile ? "mobile" : "desktop";
  const button = (name, scope = page) =>
    scope.getByRole("button", { name, exact: typeof name === "string" });
  const live = page.getByRole("region", { name: "Live tutor" });
  const practice = live.getByRole("region", { name: "Board practice" });
  const teach = live.getByRole("region", { name: "Teach back" });
  const video = page.locator("video");
  const tap = (locator) => (mobile ? locator.tap() : locator.click());
  const screenshot = async (name) => {
    if (!mobile) await page.mouse.move(0, 0);
    await page.screenshot({
      path: fileURLToPath(new URL(mode + "-" + name + ".png", shots)),
      animations: "disabled",
    });
  };
  const held = async () => {
    const bookmark = await video.evaluate((v) => [v.paused, v.currentTime]);
    assert.deepEqual(
      bookmark,
      [true, 9],
      "Activities must not advance the lesson",
    );
  };
  const open = async (label) => {
    await tap(button("Board tools", live));
    await tap(live.getByText(label, { exact: true }));
    if (label === "Teach back") await teach.waitFor();
    else await practice.locator(".bp-activity:visible").waitFor();
    await held();
  };
  const done = async (scope) => {
    await tap(button("Done", scope));
    await scope.waitFor({ state: "hidden" });
    await held();
  };
  try {
    await page.goto(base);
    if (mobile) await tap(button("Open navigation"));
    await tap(button(/^How a network sees a cat\. Status/));
    await page.waitForFunction(
      () => document.querySelector("video")?.readyState >= 1,
    );
    await video.evaluate((v) => {
      v.pause();
      v.currentTime = 9;
    });
    await page.waitForFunction(() => {
      const v = document.querySelector("video");
      return !v.seeking && v.readyState >= 2 && v.currentTime === 9;
    });
    await tap(button("Ask Chalk"));
    await live.waitFor();
    assert.equal(await live.locator("aside").count(), 0);
    await screenshot("welcome");
    await open("Find an edge");
    const cells = practice.locator(".bp-cell");
    assert.equal(await cells.count(), 64);
    // Choose a high-contrast pair from the *displayed* colors. The correct
    // location depends on the decoded frame, not the order of an answer key.
    const [edge, flat] = await cells.evaluateAll((items) => {
      const light = items.map((item) => {
        const [r, g, b] = item.style.backgroundColor.match(/\d+/g).map(Number);
        return 0.299 * r + 0.587 * g + 0.114 * b;
      });
      const contrast = light.map((v, i) =>
        Math.max(
          ...[i - 8, i + 8, i % 8 ? i - 1 : i, i % 8 === 7 ? i : i + 1].map(
            (j) => Math.abs(v - (light[j] ?? v)),
          ),
        ),
      );
      return [
        contrast.indexOf(Math.max(...contrast)),
        contrast.indexOf(Math.min(...contrast)),
      ];
    });
    await screenshot("edge");
    await tap(cells.nth(flat));
    await practice.locator('.bp-cell[data-result="wrong"]').waitFor();
    await button("Explain this", practice).waitFor();
    if (mobile) await tap(cells.nth(edge));
    else {
      await cells.first().focus();
      for (let i = 0; i < Math.floor(edge / 8); i++)
        await page.keyboard.press("ArrowDown");
      for (let i = 0; i < edge % 8; i++)
        await page.keyboard.press("ArrowRight");
      assert.equal(
        await cells
          .nth(edge)
          .evaluate((cell) => cell === document.activeElement),
        true,
      );
      await page.keyboard.press("Enter");
    }
    await practice.locator('.bp-cell[data-result="right"]').waitFor();
    await done(practice);

    await open("Point it out");
    await tap(button("Skip", practice));
    await practice.waitFor({ state: "hidden" });
    await open("Point it out");
    await practice.getByText(history.at(-1), { exact: true }).waitFor();
    // Spot letters are shuffled. Match the picture by its position.
    const spots = practice.locator(".bp-target");
    const spot = async (column) => {
      const left = await spots.evaluateAll((items) =>
        items.map((item) => item.getBoundingClientRect().left),
      );
      assert.equal(left.length, labels.length);
      return spots.nth(left.indexOf([...left].sort((a, b) => a - b)[column]));
    };
    await screenshot("point");
    await tap(await spot(0));
    await practice.locator('.bp-target[data-result="wrong"]').waitFor();
    await tap(await spot(2));
    await practice.locator('.bp-target[data-result="right"]').waitFor();
    await done(practice);

    await open("Connect the labels");
    const label = practice.locator(".bp-label");
    await screenshot("connect");
    for (let i = 0; i < labels.length; i++) {
      const index = labels.indexOf(await label.innerText());
      assert.ok(index >= 0, "A label from the paused lesson should be offered");
      const target = await spot(index);
      if (!mobile && !i) await label.dragTo(target);
      else await tap(target);
      await practice
        .locator('.bp-target[data-result="right"]')
        .nth(i)
        .waitFor();
      if (i < labels.length - 1) await tap(button("Next label", practice));
    }
    await done(practice);
    assert.equal(
      turns.length,
      0,
      "Opening and playing quizzes must not send a tutor request",
    );

    await open("Teach back");
    const input = live.getByLabel("Ask about this moment");
    await input.fill(answer);
    await tap(button("Send question", live));
    await teach.getByText(correction, { exact: true }).waitFor();
    assert.equal(turns.length, 1);
    assert.equal(turns[0].intent, "teach_back");
    assert.equal(turns[0].question, answer);
    assert.equal(turns[0].atMs, 9000);
    assert.equal(turns[0].language, settings.language);
    await screenshot("teach-back");
    await tap(teach.getByText("Lesson evidence"));
    await teach.getByText(cue.phrase, { exact: true }).waitFor();
    await tap(button("Revise", teach));
    assert.equal(await input.inputValue(), answer);
    await tap(button("Send question", live));
    await teach.getByText(correction, { exact: true }).waitFor();
    await done(teach);
    assert.equal(turns.length, 2);
    await tap(button("Return to paused video", live));
    await live.waitFor({ state: "hidden" });
    await held();
    await tap(button("Ask Chalk"));
    await live.waitFor();
    await held();
    assert.equal(await practice.isVisible(), false);
    assert.equal(await teach.isVisible(), false);
    await tap(button("Resume video at 0:09", live));
    await page.waitForFunction(() => {
      const v = document.querySelector("video");
      return !v.paused && v.currentTime > 9;
    });
    assert.ok(
      moments.length && moments.every((t) => t === 9000),
      "Wrong context bookmark",
    );
    assert.equal(await page.evaluate(() => !!window.micTried), false);
    assert.deepEqual(errors, []);
    console.log(
      mode + " passed: paused frame, edge, tap, match, teach-back, resume",
    );
  } catch (error) {
    console.error(mode, { errors, moments });
    await screenshot("failure");
    throw error;
  } finally {
    await context.close();
  }
}
await mkdir(shots, { recursive: true });
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--use-fake-device-for-media-stream"],
});
try {
  await exercise(browser, false);
  await exercise(browser, true);
} finally {
  await browser.close();
}
