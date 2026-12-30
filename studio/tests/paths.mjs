import assert from "node:assert/strict";
import { chooseComposerOption } from "./composerPicker.mjs";

const chapterButton = (button, number) =>
  button(new RegExp("^Chapter " + number + " · "));

async function expectChapter(button, number) {
  assert.equal(
    await chapterButton(button, number).getAttribute("aria-current"),
    "step",
  );
}

// Intercept every chapter and lesson request. Simulate a dropped reply, then
// require a read-only status check and fresh consent before another POST.
export async function checkChapterRetry(studio, session) {
  const page = await studio.context().newPage();
  const button = (name) =>
    page.getByRole("button", { name, exact: typeof name === "string" });
  const old = {
    id: "old-job",
    title: "Halves",
    status: "failed",
    error: "plan_invalid",
    createdAt: 1,
    updatedAt: 1,
    sceneEnds: [],
    segments: [],
  };
  const next = { ...old, id: "new-job", status: "queued", error: null };
  const chapter = {
    title: "Halves",
    objective: "Share a square",
    completed: false,
    jobId: old.id,
    jobStatus: old.status,
    jobError: old.error,
    canRetry: true,
  };
  const path = {
    id: "parts",
    status: "ready",
    title: "Learn fractions",
    level: "beginner",
    language: "en-IN",
    chapters: [{ ...chapter, jobId: "blocked", canRetry: false }, chapter],
  };
  const submissions = [];
  const failedOutline = {
    ...path,
    id: "outline",
    title: null,
    goal: "Learn to read music",
    status: "failed",
    level: "advanced",
    chapters: [],
  };
  let enabled = false;
  let reads = 0;
  try {
    await page.route("**/v1/session", (route) =>
      route.fulfill({
        json: {
          ...session,
          config: { ...session.config, generation_enabled: enabled },
        },
      }),
    );
    await page.route(/\/v1\/(paths|jobs)(\/.*)?$/, (route) => {
      const req = route.request();
      const endpoint = new URL(req.url()).pathname;
      if (req.method() === "POST") {
        submissions.push({
          endpoint,
          key: req.headers()["idempotency-key"],
          body: req.postDataJSON(),
        });
        if (submissions.length === 1) return route.abort();
        Object.assign(chapter, {
          jobId: next.id,
          jobStatus: next.status,
          jobError: null,
          canRetry: false,
        });
        return route.fulfill({
          status: 202,
          json: { id: next.id, status: next.status },
        });
      }
      switch (endpoint) {
        case "/v1/paths":
          return route.fulfill({
            json: { items: [path, failedOutline], cursor: null },
          });
        case "/v1/paths/outline":
          return route.fulfill({ json: failedOutline });
        case "/v1/paths/parts":
          // Simulate an already accepted outline and a lost status response.
          assert.equal(req.method(), "GET");
          reads++;
          if (reads === 1)
            return route.fulfill({
              json: { ...path, status: "running", chapters: [] },
            });
          if (reads === 2) return route.fulfill({ status: 503 });
          return route.fulfill({ json: path });
        case "/v1/jobs":
          return route.fulfill({ json: { items: [old], cursor: null } });
        case "/v1/jobs/old-job":
          return route.fulfill({ json: old });
        case "/v1/jobs/new-job":
          return route.fulfill({ json: next });
        default:
          return route.abort();
      }
    });
    async function visit() {
      await page.goto(studio.url());
      await button("Learning paths").click();
      await button(/Learn fractions/).click();
      await chapterButton(button, 1).click();
      await button("Open lesson").waitFor();
      assert.equal(await button("Retry chapter").count(), 0);
      await chapterButton(button, 2).click();
      await button("Retry chapter").waitFor();
      await expectChapter(button, 2);
    }
    await visit();
    assert.equal(reads, 3);
    assert.equal(submissions.length, 0);
    assert(await button("Retry chapter").isDisabled());
    assert(await button("Open lesson").isEnabled());
    enabled = true;
    await visit();
    await button("All paths").click();
    await button("New path").click();
    const goal = page.getByLabel("Learning goal");
    await button("Photography").click();
    const draft = await goal.inputValue();
    assert.match(draft, /photos/);
    await button("All paths").click();
    await button(/Learn to read music/).click();
    await button("Edit goal").click();
    assert.equal(await goal.inputValue(), failedOutline.goal);
    assert(await page.getByRole("radio", { name: /advanced/i }).isChecked());
    await goal.fill("Change this outline");
    await button("All paths").click();
    await button("New path").click();
    assert.equal(await goal.inputValue(), draft);
    assert(await page.getByRole("radio", { name: /beginner/i }).isChecked());
    assert.equal(submissions.length, 0);
    await button("All paths").click();
    await button(/Learn fractions/).click();
    await chapterButton(button, 2).click();
    await button("Open lesson").click();
    await page.getByText(/lesson plan failed validation/).waitFor();
    await button("Learning paths").click();
    await expectChapter(button, 2);
    await button("Retry chapter").click();
    await page.getByText(/additional charges/).waitFor();
    await button("Cancel").click();
    assert.equal(submissions.length, 0);
    await button("Retry chapter").click();
    await button("Confirm paid retry").click();
    await button("Check chapter status").waitFor();
    await chapterButton(button, 1).click();
    await chapterButton(button, 2).click();
    assert.equal(await button("Retry chapter").count(), 0);
    await button("Check chapter status").click();
    await button("Retry chapter").waitFor();
    await expectChapter(button, 2);
    assert.equal(submissions.length, 1);
    await visit();
    await button("Retry chapter").click();
    await button("Confirm paid retry").evaluate((button) => {
      button.click();
      button.click();
    });
    await page.getByLabel("Video progress").waitFor();
    assert.equal(submissions.length, 2);
    assert.deepEqual(submissions[0], submissions[1]);
    assert.equal(submissions[0].endpoint, "/v1/paths/parts/chapters/1/retry");
    assert.ok(submissions[0].key);
    assert.deepEqual(submissions[0].body, { jobId: old.id });
    await button("Learning paths").click();
    await button("Open lesson").waitFor();
    await expectChapter(button, 2);
    assert.equal(await button("Retry chapter").count(), 0);
  } finally {
    await page.close();
  }
}

export async function pathFlow(page, button, screenshot) {
  const base = new URL(page.url()).origin;
  const section = page.getByRole("region", { name: "Learning paths" });
  const picker = (name) => section.getByRole("combobox", { name, exact: true });
  const posts = [];
  const observe = (r) => {
    if (r.method() === "POST" && r.url().startsWith(base + "/v1/paths"))
      posts.push(r.url());
  };
  page.on("request", observe);
  await button("Learning paths").click();
  await button("New path").click();
  await page
    .getByLabel("Learning goal")
    .fill("Learn fractions by sharing a square");
  await chooseComposerOption(picker("Path language"), "en-IN");
  assert.ok(await page.getByRole("radio", { name: /beginner/i }).isChecked());
  const [planned] = await Promise.all([
    page.waitForResponse(
      (r) => r.url() === base + "/v1/paths" && r.request().method() === "POST",
    ),
    button("Plan my path").click(),
  ]);
  assert.equal(planned.status(), 202);
  const { id } = await planned.json();
  const path = base + "/v1/paths/" + id;
  await page
    .getByRole("heading", { name: "Fractions by sharing", exact: true })
    .waitFor({ timeout: 30000 });
  // A single chapter panel changes with the outline. Exploring all three
  // chapters and the optional checks must never start video generation.
  await expectChapter(button, 1);
  for (const n of [2, 3, 1]) {
    await chapterButton(button, n).click();
    await expectChapter(button, n);
    assert.equal(await button("Generate video").count(), 1);
    assert(await button("Generate video").isEnabled());
  }
  await button("Check what I know").click();
  await expectChapter(button, 1);
  assert.equal(await button("Generate video").count(), 0);
  await button("I’m not sure").click();
  await page.getByText("Review this idea").waitFor();
  await button("Next question").click();
  await expectChapter(button, 2);
  await button("One half").click();
  await page.getByText("Correct", { exact: true }).waitFor();
  await button("Back to chapters").click();
  await chapterButton(button, 2).click();
  await button("Mark complete").click();
  await button("Mark incomplete").waitFor();
  await expectChapter(button, 2);
  await button("Try a new example").click();
  await button("Two").click();
  await page.getByText("Practice · 1 of 1 correct").waitFor();
  await page.getByText("1 of 3 complete").waitFor();
  await page.reload();
  await button("Learning paths").click();
  await button(/Fractions by sharing/).click();
  await chapterButton(button, 2).click();
  await button("Mark incomplete").waitFor();
  await page.getByText("Predictions · 1 of 2 correct").waitFor();
  await page.getByText("Practice · 1 of 1 correct").waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await button("Show chapters").click();
  await expectChapter(button, 2);
  await screenshot("chapter-map");
  assert.ok(await section.evaluate((el) => el.scrollWidth <= el.clientWidth));
  await chapterButton(button, 1).click();
  await button("Show chapters").waitFor();
  await chapterButton(button, 1).waitFor({ state: "hidden" });
  await button("Mark complete").waitFor();
  assert.ok(await section.evaluate((el) => el.scrollWidth <= el.clientWidth));
  await page.setViewportSize({ width: 1365, height: 768 });
  await expectChapter(button, 1);
  await chooseComposerOption(picker("Video length"), 30);
  assert.deepEqual(posts, [base + "/v1/paths"]);
  const [generated] = await Promise.all([
    page.waitForResponse(path + "/chapters/0/generate"),
    button("Generate video").click(),
  ]);
  assert.equal(generated.status(), 202);
  const { seconds, language } = generated.request().postDataJSON();
  assert.equal(seconds, 30);
  assert.equal(language, "en-IN");
  const job = await generated.json();
  await button("Delete").waitFor();
  await button("Back to learning path").click();
  await expectChapter(button, 1);
  assert.equal(await picker("Video length").count(), 0);
  await button("Open lesson").click();
  await button("Delete").waitFor();
  assert.equal(posts.length, 2);
  await button("Learning paths").click();
  await button("Delete path").click();
  await button("Confirm deletion").click();
  await page.getByText("Start with a goal").waitFor();
  assert.equal((await page.request.get(path)).status(), 404);
  const lesson = base + "/v1/jobs/" + job.id;
  assert.equal((await page.request.get(lesson)).status(), 200);
  const removed = await page.request.delete(lesson, {
    headers: { "X-Chalk-Request": "studio-v1", Origin: base },
  });
  assert.ok(removed.ok());
  page.off("request", observe);
}
