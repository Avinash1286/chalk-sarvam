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

async function checkNotes(page, width) {
  const path = "/lesson/neurons#notes";
  await page.locator('.welcome a[href="' + path + '"]').click();
  await page.waitForURL(path);
  await page.reload();
  const section = page.locator("#note-pages");
  await section.waitFor();
  const player = page.locator("video");
  assert.equal(await player.count(), 1);
  assert(await player.evaluate((v) => v.paused));
  assert.equal(await page.locator("input[type=file]").count(), 0);
  const links = section.locator("a");
  assert.equal(await links.count(), 2);
  for (const n of [1, 2]) {
    const anchor = links.nth(n - 1);
    assert.equal(
      await anchor.getAttribute("href"),
      "/neurons-study-notes.pdf#page=" + n,
    );
    assert.equal(await anchor.getAttribute("target"), "_blank");
  }
  if (width === 1440) {
    const pdf = await page.request.get("/neurons-study-notes.pdf", {
      maxRedirects: 0,
    });
    assert.equal(pdf.status(), 200);
    assert.match(pdf.headers()["content-type"], /^application\/pdf/);
    assert.equal((await pdf.body()).subarray(0, 5).toString(), "%PDF-");
    await pdf.dispose();
  }
  await checkLayout(page, "notes", width);
  const concepts = section.locator("button");
  assert.equal(await concepts.count(), 4);
  await page.waitForFunction(
    () => document.querySelector("video")?.textTracks[0]?.cues?.length,
  );
  for (const [index, cue] of [1, 4, 6, 11].entries()) {
    await concepts.nth(index).press("Enter");
    await page.waitForFunction(
      (cue) => {
        const v = document.querySelector("video");
        return (
          !v.paused &&
          !v.seeking &&
          Math.abs(v.currentTime - v.textTracks[0].cues[cue].startTime) < 1
        );
      },
      cue,
      { timeout: 7500 },
    );
  }
  await page.locator("[data-translation]").click();
  assert.equal(await page.locator(".note-guide").getAttribute("lang"), "hi");
  await checkLayout(page, "notes-hi", width);
  await page.locator("[data-guide-toggle]").click();
  await section.waitFor({ state: "hidden" });
  await page.goBack();
  await page.locator(".welcome").waitFor();
  console.log(width + "px PDF companion and four timed concept jumps passed");
}

async function checkTour(page, width) {
  await page.locator(".welcome [data-short-tour]").click();
  const clip = page.locator("dialog video");
  await page.waitForFunction(
    () => document.querySelector("dialog video")?.currentTime > 0.05,
  );
  assert(
    await clip.evaluate(
      (v) =>
        v.duration > 14 &&
        v.duration < 16 &&
        v.textTracks[0].mode === "showing",
    ),
  );
  await checkLayout(page, "tour", width);
  const handle = await clip.elementHandle();
  await page.locator(".tour a").click();
  const board = page.locator("[data-board-example]");
  await board.waitFor();
  assert(await handle.evaluate((v) => v.paused && !v.isConnected));
  const step = board.locator("[data-board-step]").nth(1);
  await step.click();
  for (const branch of ["release", "firing"]) {
    await board.locator("[data-board-followup=" + branch + "]").click();
    await board.locator("[data-board-language]").click();
    assert.equal(
      await board.getAttribute("lang"),
      branch === "release" ? "hi" : "en",
    );
    await checkLayout(page, "tour-" + branch, width);
  }
  await board.locator("[data-board-original]").click();
  assert.equal(await step.getAttribute("aria-pressed"), "true");
  assert(
    await page
      .locator("video")
      .evaluate((v) => v.paused && Math.abs(v.currentTime - 24.208) < 0.01),
  );
  await board.locator("[data-board-resume]").click();
  await page.waitForFunction(
    () => document.querySelector("video").currentTime > 24.3,
  );
  await page.goBack();
  await page.locator(".welcome").waitFor();
  console.log(width + "px preview, bilingual follow-ups and resume passed");
}
async function checkJudgeExpiry(browser) {
  if (!process.env.VITE_JUDGE_URL || !process.env.VITE_JUDGE_END) return;
  const end = Date.parse(process.env.VITE_JUDGE_END);
  const page = await browser.newPage({ baseURL, serviceWorkers: "block" });
  try {
    await page.route("**/*", (route) =>
      new URL(route.request().url()).origin === baseURL
        ? route.continue()
        : route.abort(),
    );
    await page.clock.install({ time: new Date(end - 60_000) });
    await page.goto("/");
    const link = page.locator(".judge-link");
    await link.waitFor();
    assert.equal(await link.getAttribute("href"), process.env.VITE_JUDGE_URL);
    await page.clock.fastForward(61_000);
    await link.waitFor({ state: "detached" });
    await page.reload();
    await page.locator(".welcome").waitFor();
    assert.equal(await link.count(), 0);
    console.log(
      "Judge sign-in expires on open pages and stays hidden after reload",
    );
  } finally {
    await page.close();
  }
}

async function checkGalleryJump(page) {
  const heading = page.locator(".library-head h1:focus");
  await heading.waitFor();
  assert(
    await heading.evaluate((element) => {
      const main = element.closest("main").getBoundingClientRect();
      const cards = document.querySelector(".cards").getBoundingClientRect();
      return (
        element.getBoundingClientRect().top >= main.top &&
        cards.top < main.bottom
      );
    }),
    "Gallery navigation should put the lessons in view",
  );
}

async function checkLanding(page, width) {
  if (width <= 880) {
    await page.getByRole("link", { name: "Browse lessons" }).click();
    await checkGalleryJump(page);
    await page.locator(".mobile .brand").click();
    assert.equal(await page.locator("main").evaluate((el) => el.scrollTop), 0);
  }
  const judge = page.locator(".judge-link");
  if (Date.now() >= Date.parse(process.env.VITE_JUDGE_END)) {
    assert.equal(await judge.count(), 0);
  } else if (process.env.VITE_JUDGE_URL) {
    assert.equal(await judge.getAttribute("href"), process.env.VITE_JUDGE_URL);
  }
  if (await judge.count()) {
    const address = new URL(await judge.getAttribute("href"));
    assert.equal(address.protocol, "https:");
    assert.equal(
      address.username + address.password + address.search + address.hash,
      "",
    );
    assert.equal(await judge.getAttribute("target"), "_blank");
  }
  const demo = page.locator(".demo-cover");
  if (process.env.VITE_SHOWCASE_DEMO === "1")
    assert.equal(await demo.count(), 1);
  if (!(await demo.count())) return;
  assert.equal(await page.locator("video").count(), 0);
  await demo.locator("img").evaluate((img) => img.decode());
  await demo.press("Enter");
  const player = await page.locator(".feature-film video").elementHandle();
  await page.waitForFunction(
    (v) =>
      v.currentTime > 0.3 &&
      v.webkitAudioDecodedByteCount > 0 &&
      v.textTracks[0]?.mode === "showing" &&
      v.textTracks[0].cues?.length > 0,
    player,
  );
  assert(
    await player.evaluate(
      (v) =>
        v.videoWidth === 1920 &&
        v.videoHeight === 1080 &&
        Math.abs(v.duration - 163.5) < 0.3,
    ),
  );
  await checkLayout(page, "showcase-demo", width);
  const [tab] = await Promise.all([
    page.waitForEvent("popup"),
    page.getByRole("link", { name: "Open video" }).click(),
  ]);
  assert.equal(await player.evaluate((video) => video.paused), true);
  await tab.close();
  await page.keyboard.press("Escape");
  await page.waitForFunction((v) => !v.isConnected && v.paused, player);
  await player.dispose();
  assert.equal(await page.locator("video").count(), 0);
  assert(await demo.evaluate((button) => document.activeElement === button));
  console.log(
    width + "px demo plays with English subtitles and stops on close",
  );
}
function card(page, lesson) {
  return page.locator('a[data-lesson][href="/lesson/' + lesson.slug + '"]');
}

async function checkExplore(page, width) {
  const path = "/lesson/neurons#explore";
  const shell = page.locator("[data-explore]");
  const step = (key) => page.locator("[data-explore-step=" + key + "]");
  const next = async (key) => {
    await page.locator("[data-explore-next]").press("Enter");
    await page.locator("[data-explore=" + key + "]").waitFor();
    await shell.locator(".explore-sheet:focus").waitFor();
    assert.equal(await step(key).getAttribute("aria-current"), "step");
    assert.equal(await shell.locator("video").count(), key === "notes" ? 1 : 0);
    assert(
      await page
        .locator("main")
        .evaluate((el) => el.scrollWidth <= el.clientWidth),
    );
  };
  await page.locator('.welcome a[href="' + path + '"]').click();
  await page.waitForURL(path);
  await page.reload();
  await shell.waitFor();
  assert.equal(await shell.locator("[data-explore-step]").count(), 5);
  assert.equal(await page.locator("input[type=file],textarea,form").count(), 0);
  assert(
    await shell
      .locator(".back")
      .evaluate((a) => a.scrollHeight <= a.clientHeight + 1),
  );
  await checkLayout(page, "explore-notes", width);
  const player = await shell.locator("video").elementHandle();
  assert(await player.evaluate((v) => v.paused));
  assert.equal(
    await shell.locator(".note-page a").last().getAttribute("href"),
    "/neurons-study-notes.pdf#page=2",
  );
  await page.locator("[data-explore-language]").click();
  await page.waitForFunction(
    () => document.querySelector("video").textTracks[1].mode === "showing",
  );
  await page.locator("[data-explore-language]").click();
  await shell.locator(".note-page button").nth(2).press("Enter");
  await page.waitForFunction(() => {
    const v = document.querySelector("video");
    const cue = v.textTracks[0].cues?.[6];
    return (
      !v.paused &&
      !v.seeking &&
      cue &&
      Math.abs(v.currentTime - cue.startTime) < 1.5
    );
  });
  // A seek can settle before the first playing event updates progress.
  await shell.getByRole("button", { name: "Notes · completed" }).waitFor();
  await next("spot");
  assert(await player.evaluate((v) => !v.isConnected && v.paused));
  await player.dispose();
  const pin = (id) => page.locator("[data-explore-spot=" + id + "]");
  await pin("gap").press("Enter");
  await shell.locator("[data-correct=false]").waitFor();
  await checkLayout(page, "explore-spot", width);
  await pin("axon").click();
  await page.locator("[data-explore-language]").click();
  assert.equal(await shell.getAttribute("lang"), "hi");
  assert(await pin("axon").isDisabled());
  await pin("gap").press("Space");
  await pin("receptor").click();
  assert.equal(await shell.locator("[data-explore-spot]:disabled").count(), 3);
  await next("tutor");
  await shell.locator("canvas.chalk-live-board").waitFor();
  await shell.locator("[data-board-followup=release]").click();
  await shell.locator("[data-board-step]:focus").waitFor();
  await shell.locator(".board-next").press("Enter");
  await shell.locator(".board-next").press("Enter");
  await shell.locator("[data-board-step]:focus").waitFor();
  assert.equal(
    await shell.locator("[data-board-step]:focus").textContent(),
    await shell.locator("[data-board-step]").last().textContent(),
  );
  await checkLayout(page, "explore-tutor-hi", width);
  await next("teach");
  const compare = page.locator("[data-explore-teach]");
  await compare.press("Space");
  const checks = shell.getByRole("checkbox");
  assert.equal(await checks.count(), 3);
  await checks.first().check();
  await page.locator("[data-explore-language]").click();
  assert(await checks.first().isChecked());
  await checkLayout(page, "explore-teach", width);
  await next("progress");
  assert.match(await shell.locator("h2").textContent(), /3\/4/);
  await shell.locator("[data-explore-review=teach]").click();
  await checks.nth(1).check();
  await checks.nth(2).check();
  await next("progress");
  assert.match(await shell.locator("h2").textContent(), /4\/4/);
  await checkLayout(page, "explore-progress", width);
  await shell.locator("[data-explore-reset]").click();
  await step("progress").press("Enter");
  assert.match(await shell.locator("h2").textContent(), /0\/4/);
  await page.goBack();
  await page.locator(".welcome").waitFor();
  assert.equal(await page.locator("video").count(), 0);
  console.log(
    width +
      "px sample roadmap, notes, diagram, tutor, teach-back and progress passed",
  );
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

async function checkLanguages(page, lessons, width, expanded) {
  const box = page.getByLabel("Ask a question");
  const selector = page.getByRole("combobox", { name: "Prompt language" });
  const options = await selector
    .locator("option")
    .evaluateAll((nodes) => nodes.map((option) => option.value));
  const recorded = [
    ...new Set(lessons.map((lesson) => lesson.language)),
  ].sort();
  assert.equal(new Set(options).size, 14);
  assert.deepEqual(
    (
      await selector
        .locator("optgroup")
        .first()
        .locator("option")
        .evaluateAll((nodes) => nodes.map((option) => option.value))
    ).sort(),
    recorded,
  );
  const placeholders = new Set();
  for (const name of options) {
    await selector.selectOption(name);
    const placeholder = await box.getAttribute("placeholder");
    assert(placeholder?.trim());
    placeholders.add(placeholder);
    if (name === "Urdu") assert.equal(await box.getAttribute("dir"), "rtl");
    if (expanded) {
      const hasLessons = recorded.includes(name);
      const expected = lessons.filter(
        (l) => l.language === (hasLessons ? name : "English"),
      );
      const actual = await page
        .locator(".chat .actions a")
        .evaluateAll((nodes) => nodes.map((a) => a.pathname));
      assert.deepEqual(
        actual,
        expected.map((l) => "/lesson/" + l.slug),
      );
      if (!hasLessons)
        assert(
          (await page.locator(".chat form + p").textContent()).includes(
            "preview only",
          ),
        );
      if (name === "Nepali" || name === "Telugu")
        await checkLayout(page, "prompt-" + name, width);
    }
  }
  assert.equal(placeholders.size, options.length);
  await box.fill("Draft to keep");
  await selector.selectOption("Nepali");
  assert.equal(await box.inputValue(), "Draft to keep");
  assert.equal(await box.getAttribute("lang"), "ne");
  console.log(
    width + "px",
    expanded ? "New chat" : "Gallery",
    options.length,
    "prompt languages,",
    recorded.length,
    "with recordings",
  );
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
    assert.equal(
      await toast.locator(".judge-link").count(),
      await page.locator(".welcome .judge-link").count(),
    );
    if (action === "Generate video") await checkLayout(page, "toast", width);
    await toast.getByText("Explore Gallery", { exact: true }).click();
    await toast.waitFor({ state: "hidden" });
    await checkGalleryJump(page);
  }
}

async function checkTranslation(page, lesson, width, video) {
  const toggle = page.locator("[data-translation]");
  const translated = lesson.translation;
  const hindi = lesson.language === "English";
  const code = hindi ? "hi" : "en";
  assert.equal(translated.language, hindi ? "Hindi" : "English");
  assert.equal(await toggle.getAttribute("aria-pressed"), "false");
  const player = await video.elementHandle();
  const original = await player.evaluate((v) => ({
    label: v.textTracks[0].label,
    time: v.currentTime,
    cues: Array.from(v.textTracks[0].cues, (c) => [
      c.startTime,
      c.endTime,
      c.text,
    ]),
  }));
  assert.equal(original.label, lesson.language);
  assert.equal(original.cues.length, translated.captions.length);
  await toggle.press("Enter");
  assert.equal(await toggle.getAttribute("aria-pressed"), "true");
  await page.waitForFunction(
    (v) => v.textTracks[1]?.mode === "showing" && v.textTracks[1].cues?.length,
    player,
  );
  assert.equal(await page.locator("video").count(), 1);
  const track = await player.evaluate((v) => ({
    playing:
      v.isConnected &&
      !v.paused &&
      !v.muted &&
      v.textTracks[0].mode !== "showing",
    time: v.currentTime,
    src: new URL(v.querySelectorAll("track")[1].src).pathname,
    language: v.textTracks[1].language,
    label: v.textTracks[1].label,
    cues: Array.from(v.textTracks[1].cues, (c) => [
      c.startTime,
      c.endTime,
      c.text,
    ]),
  }));
  assert(track.playing && track.time >= original.time);
  assert.equal(track.src, "/media/" + lesson.slug + "." + code + ".vtt");
  assert.equal(track.language, code);
  assert(
    track.label === translated.language ||
      (hindi && /हिन्दी|हिंदी/.test(track.label)),
  );
  assert.deepEqual(
    track.cues,
    original.cues.map(([start, end], i) => [
      start,
      end,
      translated.captions[i],
    ]),
  );
  const rows = page.locator(".transcript button");
  const lines = rows.locator(".translated-line");
  assert.deepEqual(await lines.allTextContents(), translated.captions);
  const texts = await rows.allTextContents();
  original.cues.forEach(([, , text], i) => assert(texts[i].includes(text)));
  await checkLayout(page, "translation-" + lesson.slug, width);
  await lines.nth(1).click();
  await page.waitForFunction(
    ({ v, start }) =>
      !v.paused && !v.seeking && Math.abs(v.currentTime - start) < 1,
    { v: player, start: original.cues[1][0] },
  );
  await toggle.press("Space");
  assert.equal(await toggle.getAttribute("aria-pressed"), "false");
  assert(
    await player.evaluate(
      (v) => v.isConnected && !v.paused && v.textTracks[1].mode !== "showing",
    ),
  );
  await lines.first().waitFor({ state: "hidden" });
  await player.dispose();
}

async function checkBoardExample(page, width, video) {
  const player = await video.elementHandle();
  const demo = page.locator("[data-board-demo]");
  const example = page.locator("[data-board-example]");
  const steps = example.locator("[data-board-step]");
  const translation = page.locator("[data-translation]");
  const { time, rate } = await player.evaluate((v) => {
    const rate = v.playbackRate;
    v.playbackRate = 1.25;
    return { time: v.currentTime, rate };
  });
  async function checkPaused() {
    assert.equal(await page.locator("video").count(), 1);
    assert(
      await player.evaluate(
        (v, time) =>
          v.isConnected &&
          v.paused &&
          v.currentTime === time &&
          v.playbackRate === 1.25,
        time,
      ),
    );
  }

  await demo.click();
  await example.locator("canvas.chalk-live-board").waitFor();
  await checkPaused();
  assert.equal(await example.getAttribute("lang"), "en");
  assert.equal(await steps.count(), 3);
  for (const i of [1, 2, 0, 1]) {
    await steps.nth(i).click();
    assert.equal(await steps.nth(i).getAttribute("aria-pressed"), "true");
    assert.equal(
      await example.locator('[data-board-step][aria-pressed="true"]').count(),
      1,
    );
  }
  for (const lang of ["hi", "en"]) {
    await translation.press("Enter");
    assert.equal(await example.getAttribute("lang"), lang);
    assert.equal(await steps.nth(1).getAttribute("aria-pressed"), "true");
    await checkPaused();
    if (lang === "hi") await checkLayout(page, "board-example", width);
  }
  assert.equal(await translation.getAttribute("aria-pressed"), "false");
  await demo.click();
  await example.waitFor({ state: "hidden" });
  await checkPaused();

  await demo.click();
  await example.waitFor();
  await checkPaused();
  // Capture the first play event before the media clock can advance during assertions.
  const resume = await player.evaluateHandle((v) => {
    const state = {};
    v.addEventListener(
      "play",
      () => {
        state.time = v.currentTime;
        state.rate = v.playbackRate;
      },
      { once: true },
    );
    return state;
  });
  await page.locator("[data-board-resume]").click();
  await example.waitFor({ state: "hidden" });
  await page.waitForFunction(
    ({ v, resume }) =>
      v.isConnected && !v.paused && !v.seeking && v.currentTime > resume.time,
    { v: player, resume },
  );
  await player.evaluate((v, rate) => {
    v.pause();
    v.playbackRate = rate;
  }, rate);
  const resumed = await resume.jsonValue();
  await resume.dispose();
  assert.equal(resumed.rate, 1.25);
  assert(
    Math.abs(resumed.time - time) < 0.1,
    "Example changed the playback position",
  );
  await player.dispose();
}

async function checkPractice(page, lesson, width, video) {
  assert.equal(lesson.practice.length, 2);
  const [first, second] = lesson.practice;
  const timed = lesson.slug === "neurons" && width === 1440;
  const toggle = page.locator("[data-practice-toggle]");
  const panel = page.locator(".practice");
  const choices = panel.locator(".practice-choice");
  const feedback = panel.locator(".practice-feedback");
  const advance = panel.locator("[data-advance]");
  const result = panel.locator(".practice-result");
  const player = await video.elementHandle();
  const paused = async () => {
    assert.equal(await page.locator("video").count(), 1);
    assert(await player.evaluate((v) => v.isConnected && v.paused));
  };

  async function answer(q, correct) {
    const question = panel.locator(".practice-question");
    await question.waitFor();
    assert.equal(await question.textContent(), q.question);
    assert.equal(await choices.count(), 3);
    for (const [i, choice] of q.choices.entries()) {
      assert((await choices.nth(i).textContent()).includes(choice));
      assert(await choices.nth(i).isEnabled());
    }
    await choices.nth(correct ? q.answer : (q.answer + 1) % 3).press("Enter");
    await feedback.waitFor();
    assert.equal(await feedback.getAttribute("data-correct"), String(correct));
    assert((await feedback.textContent()).includes(q.explanation));
    assert.equal(
      await panel.locator('.practice-choice[aria-disabled="true"]').count(),
      3,
    );
    // Keyboard activation must not let a learner change a scored answer.
    await choices.nth(q.answer).press("Enter");
    assert.equal(await feedback.getAttribute("data-correct"), String(correct));
  }

  async function replay(q) {
    const button = panel.locator("[data-replay]");
    const cueIndex = await player.evaluate(
      (v, ms) =>
        Array.from(v.textTracks[0].cues).findIndex(
          (c) => Math.round(c.startTime * 1000) === ms,
        ),
      q.startMs,
    );
    assert(cueIndex >= 0);
    assert.equal(
      await button.locator("time").textContent(),
      await page.locator(".transcript time").nth(cueIndex).textContent(),
    );
    await button.click();
    await page.waitForFunction(
      ({ v, start }) =>
        v.isConnected &&
        !v.paused &&
        !v.seeking &&
        v.readyState >= 2 &&
        Math.abs(v.currentTime - start) < 1,
      { v: player, start: q.startMs / 1000 },
    );
    assert.equal(await page.locator("video").count(), 1);
  }

  await toggle.click();
  await panel.waitFor();
  assert.equal(await toggle.getAttribute("aria-expanded"), "true");
  await paused();
  await answer(first, false);
  await checkLayout(page, "practice-" + lesson.slug, width);
  // Switching text after an answer must preserve the choice, score and replay cue.
  const translation = page.locator("[data-translation]");
  for (const q of [lesson.translation.practice[0], first]) {
    await translation.press("Enter");
    await paused();
    assert.equal(
      await panel.locator(".practice-question").textContent(),
      q.question,
    );
    const options = await choices.allTextContents();
    q.choices.forEach((choice, i) => assert(options[i].includes(choice)));
    assert.equal(
      await choices.nth((first.answer + 1) % 3).getAttribute("aria-pressed"),
      "true",
    );
    assert.equal(await feedback.getAttribute("data-correct"), "false");
    assert((await feedback.textContent()).includes(q.explanation));
    if (q !== first)
      await checkLayout(page, "translated-practice-" + lesson.slug, width);
  }
  await replay(first);
  if (timed) {
    await page.waitForFunction((v) => v.paused, player, {
      timeout: first.endMs - first.startMs + 10000,
    });
    const stopMs = await player.evaluate((v) =>
      Math.round(v.currentTime * 1000),
    );
    assert(
      Math.abs(stopMs - first.endMs) < 350,
      "Replay missed the cue boundary",
    );
    console.log("Practice replay", lesson.slug, {
      stopMs,
      expectedMs: first.endMs,
    });
  }
  await advance.click();
  await paused();
  await translation.press("Enter");
  await answer({ ...second, ...lesson.translation.practice[1] }, true);
  await replay(second);
  await advance.click();
  await paused();
  await result.waitFor();
  assert.equal(await result.getAttribute("data-score"), "1");
  await panel.locator("[data-retry]").click();
  await answer({ ...first, ...lesson.translation.practice[0] }, true);
  await translation.press("Enter");
  assert.equal(await feedback.getAttribute("data-correct"), "true");
  assert((await feedback.textContent()).includes(first.explanation));
  await advance.click();
  await result.waitFor();
  assert.equal(await result.getAttribute("data-score"), "2");
  await panel.locator("[data-restart]").click();
  await answer(first, true);
  await replay(first);
  await toggle.click();
  await panel.waitFor({ state: "hidden" });
  assert.equal(await toggle.getAttribute("aria-expanded"), "false");
  await paused();

  if (timed) {
    // The last line starts after the prior replay's stop point. A stale
    // boundary would immediately pause normal transcript playback here.
    const last = page.locator(".transcript button").last();
    if (!(await last.isVisible())) await page.locator("summary").click();
    await last.click();
    await page.waitForFunction((v) => {
      const cues = v.textTracks[0].cues;
      return (
        !v.paused &&
        !v.seeking &&
        v.currentTime > cues[cues.length - 1].startTime + 0.5
      );
    }, player);
  }
  await player.dispose();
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
  if (lesson.slug === "neurons") await checkBoardExample(page, width, video);
  else assert.equal(await page.locator("[data-board-demo]").count(), 0);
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
    await checkTranslation(page, lesson, width, video);
  }
  await checkPractice(page, lesson, width, video);
  await page.goBack();
  await card(page, lesson).waitFor();
  await card(page, lesson).locator(".practiced").waitFor();
  assert(
    await page
      .locator("video")
      .evaluateAll((players) => players.every((v) => v.paused || v.muted)),
  );
  console.log(
    width + "px",
    lesson.slug,
    "1080p, decoded audio, seek, range, bilingual captions, practice, replay, retry and back passed",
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
      pathname === "/neurons-study-notes.pdf" ||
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
  await checkJudgeExpiry(browser);
  for (const width of [1440, 375, 320]) {
    await page.setViewportSize({ width, height: width < 500 ? 740 : 900 });
    await page.goto("/");
    await gallery(page, lessons, width);
    await checkLanding(page, width);
    await checkExplore(page, width);
    await checkTour(page, width);
    await checkNotes(page, width);
    await checkLanguages(page, lessons, width, false);
    await checkToast(page, width);
    const openMenu = async () => {
      if (width < 880)
        await page.getByRole("button", { name: "Open navigation" }).click();
    };
    await openMenu();
    await page.getByRole("link", { name: "New chat" }).click();
    assert.equal(
      await page.getByLabel("Prompt language").inputValue(),
      "Nepali",
    );
    assert.equal(
      await page.locator(".chat .note-entry").getAttribute("href"),
      "/lesson/neurons#notes",
    );
    await checkLanguages(page, lessons, width, true);
    await page.getByLabel("Ask a question").fill("Explain a prism");
    for (const action of ["Enter", "Voice input"]) {
      if (action === "Enter")
        await page.getByLabel("Ask a question").press("Enter");
      else await page.getByRole("button", { name: action }).click();
      await page
        .getByRole("status")
        .getByText("Video generation is currently unavailable to the public.")
        .waitFor();
      await page.keyboard.press("Escape");
      await page.getByRole("status").waitFor({ state: "hidden" });
      assert.equal(
        await page.getByLabel("Ask a question").inputValue(),
        "Explain a prism",
      );
    }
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
  // A missing translation file must not make the existing lesson unusable.
  const samplePath = "/lesson/" + sample.slug;
  const suffix = sample.translation.language === "English" ? "en" : "hi";
  await page.route("**/media/" + sample.slug + "." + suffix + ".vtt", (route) =>
    route.abort(),
  );
  await page.goto(samplePath);
  await page.locator("summary").click();
  await page.locator("[data-translation]").click();
  await page.getByText(/Subtitles couldn/).waitFor();
  assert.equal(await page.getByRole("alert").count(), 0);
  await page.locator(".translated-line").first().click();
  await page.waitForFunction(
    () => document.querySelector("video").currentTime > 0.5,
  );
  await page.locator("[data-practice-toggle]").click();
  assert.equal(
    await page.locator(".practice-question").textContent(),
    sample.translation.practice[0].question,
  );
  assert.deepEqual(errors, []);
  console.log(
    "Missing subtitles handled. Playback, transcript and practice available.",
  );
  console.log(
    "Gallery passed. No backend, external requests or microphone access.",
  );
} finally {
  await browser?.close();
  await server?.close();
}
