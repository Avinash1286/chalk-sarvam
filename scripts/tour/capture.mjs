// Capture the signed-out local build. No requests to Studio or providers.
import assert from "node:assert/strict";
import { join, resolve } from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import { chromium } from "playwright";
import { preview } from "vite";

const out = resolve("outputs/jury28/capture");
await mkdir(out, { recursive: true });
const server = await preview({
  configFile: false,
  envDir: false,
  publicDir: false,
  root: resolve("showcase"),
  build: { outDir: "gallery-dist" },
  preview: { host: "127.0.0.1", port: 0, strictPort: true },
});
const origin = "http://127.0.0.1:" + server.httpServer.address().port;
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage({
    viewport: { width: 1380, height: 1550 },
    deviceScaleFactor: 2,
    serviceWorkers: "block",
  });
  page.setDefaultTimeout(8000);
  const errors = [];
  await page.route("**/*", (r) => {
    const req = r.request(),
      url = new URL(req.url());
    if (
      url.origin === origin &&
      req.method() === "GET" &&
      !url.pathname.startsWith("/v1/")
    )
      return r.continue();
    errors.push("Unexpected network request");
    return r.abort();
  });
  page.on("pageerror", () => errors.push("Page error"));
  const q = (s) => page.locator(s);
  const shots = {};
  async function shot(id, region, target = null) {
    await page.mouse.move(0, 0);
    const [first, last] = Array.isArray(region) ? region : [region, region];
    const rect = await first.boundingBox(),
      bottom = await last.boundingBox();
    rect.height = bottom.y + bottom.height - rect.y;
    if (id.endsWith("-next")) rect.width = bottom.x + bottom.width - rect.x;
    assert(
      rect?.height > 0 && rect.y >= 0 && rect.y + rect.height <= 1550,
      id + " outside frame",
    );
    const { x, y, width, height } = rect;
    const data = { width, height };
    if (target) {
      const hit = await target.boundingBox();
      assert(hit);
      const u = (hit.x + hit.width / 2 - x) / width,
        v = (hit.y + hit.height / 2 - y) / height;
      assert(u >= 0 && u <= 1 && v >= 0 && v <= 1, id + " hidden click");
      data.tap = [u, v];
    }
    await page.screenshot({ path: join(out, id + ".png"), clip: rect });
    shots[id] = data;
  }
  const ready = () =>
    page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all(
        [...document.images]
          .filter((i) => i.getBoundingClientRect().width)
          .map((i) => i.decode()),
      );
    });
  const map = q(".explore-map"),
    next = q("[data-explore-next]"),
    chapters = q(".note-page button");
  const study = q(".explore-sheet");
  const diagram = q(".explore-diagram");
  const spot = (part) => q("[data-explore-spot=" + part + "]");
  async function sample(id, control) {
    await shot(id, study, control);
    if (id !== "question") await shot(id + "-detail", diagram, control);
    await control.click();
  }
  async function jump(index) {
    await chapters.nth(index).click();
    const ms = [3573, 12790, 24208, 48115][index];
    await page.waitForFunction((start) => {
      const v = document.querySelector("video");
      return (
        !v.paused &&
        !v.seeking &&
        v.currentTime >= start &&
        v.currentTime < start + 1
      );
    }, ms / 1000);
    await q("video").evaluate((v) => v.pause());
  }

  await page.goto(origin);
  const entry = q(".welcome .explore-link");
  await entry.waitFor();
  await ready();
  await shot(
    "start",
    [q(".library-head"), q(".cards a[data-lesson]").first()],
    entry,
  );
  await entry.click();
  await page.waitForURL(origin + "/lesson/neurons#explore");
  await chapters.first().waitFor();
  await shot("page-one", [map, study], chapters.nth(0));
  await jump(0);
  await next.click();
  await diagram.waitFor();
  await ready();
  await sample("question", spot("gap"));
  await q(".explore-hint[data-correct=false]").waitFor();
  await sample("hint", spot("axon"));
  await sample("axon", spot("gap"));
  await sample("gap", spot("receptor"));
  await q(".explore-hint[data-correct=true]").waitFor();
  await shot("receptors", study);
  await shot("receptors-detail", diagram);
  const language = q("[data-explore-language]");
  await language.click();
  await q("[lang=hi] .explore-diagram").waitFor();
  await shot("hindi", study);
  await language.click();

  await q("[data-explore-step=notes]").click();
  await chapters.nth(2).waitFor();
  await shot("page-two", [map, study], chapters.nth(2));
  await jump(2);
  await shot(
    "choose-tutor",
    [q(".explore-intro"), map],
    q("[data-explore-step=tutor]"),
  );

  // Step the actual tutor clock so a slow screenshot cannot drop a stroke.
  await page.clock.install({ time: new Date("2026-01-01T12:00:00Z") });
  await page.clock.pauseAt(new Date("2026-01-01T12:01:00Z"));
  const steps = q("[data-board-step]");
  async function draw(id, control, index) {
    await control.click();
    await q("[data-board-step][aria-pressed=true]").waitFor();
    assert.equal(await steps.nth(index).getAttribute("aria-pressed"), "true");
    const board = q(".chalk-live-board");
    for (let i = 0; i < 36; i++) {
      await page.clock.runFor(40);
      await shot(id + "-" + i, board);
    }
    if (index < 2)
      await shot(
        id + "-next",
        [steps.first(), steps.last()],
        steps.nth(index + 1),
      );
  }
  for (const kind of ["closed", "open"]) {
    await draw(
      kind + 0,
      kind === "closed"
        ? q("[data-explore-step=tutor]")
        : q("[data-board-followup=release]"),
      0,
    );
    await draw(kind + 1, steps.nth(1), 1);
    await draw(kind + 2, steps.nth(2), 2);
    if (kind === "closed")
      await shot(
        "follow",
        q("[data-board-followup=release]"),
        q("[data-board-followup=release]"),
      );
  }
  await page.clock.resume();
  await next.click();
  await ready();
  const teach = q("[data-explore-teach]"),
    checks = q("#teach-checklist input");
  await shot("teach", study, teach);
  await teach.click();
  for (const index of [0, 2]) {
    await shot("check" + index, q("#teach-checklist"), checks.nth(index));
    await checks.nth(index).check();
  }
  await next.click();
  const report = q(".explore-report"),
    again = q("[data-explore-review=teach]");
  assert.match(await report.textContent(), /3\/4/);
  await shot("revisit", report, again);
  await again.click();
  await shot("check1", q("#teach-checklist"), checks.nth(1));
  await checks.nth(1).check();
  await next.click();
  assert.match(await report.textContent(), /4\/4/);
  await shot("progress", report);
  assert.deepEqual(errors, []);
  await writeFile(join(out, "shots.json"), JSON.stringify(shots));
  console.log(
    "Captured",
    Object.keys(shots).length,
    "Chrome views. Four activities complete.",
  );
} finally {
  await browser.close();
  await server.close();
}
