import assert from "node:assert/strict";
import { openModelSettings, saveAndReturn } from "./models.mjs";

// The auth harness intercepts every request. Print our own tiny PDF in memory
// so the actual local PDF.js worker and its page navigation run in Chrome.
export async function checkStudy(studio, settings) {
  const page = await studio.context().newPage();
  try {
    const pages = Array.from({ length: 6 }, (_, i) => ({
      number: i + 1,
      text: "Private page " + (i + 1),
      needsOcr: false,
    }));
    await page.setContent(
      pages
        .map((p) => '<p style="break-after:page">' + p.text + "</p>")
        .join(""),
    );
    const pdf = await page.pdf();
    const note = {
      id: "notes",
      title: "Patterns.pdf",
      pages: pages.length,
      createdAt: 1,
    };
    const concepts = pages.map((p, i) => ({
      id: "c" + p.number,
      title: i === 1 ? "Unbroken".repeat(10) : "Concept " + p.number,
      summary: p.text,
      pages: [p.number],
      prerequisites: [],
    }));
    const study = { document: note.id, mode: "teach", concepts: ["c1", "c2"] };
    const job = {
      id: "lesson",
      status: "complete",
      title: "Patterns",
      details: { ...settings, topic: "Explain patterns", study },
      segments: [6, 6],
      sceneEnds: [6, 12],
      totalSeconds: 12,
      sourceIds: [["c1"], ["c2"]],
      createdAt: 1,
      updatedAt: 1,
    };
    const items = [
      {
        id: "c1",
        question: "Which is even?",
        choices: ["Two", "Three"],
        answer: 0,
        explanation: "Two is divisible by two.",
        page: 1,
        scene: 1,
        startMs: 0,
      },
      {
        id: "c2",
        question: "Explain a multiple",
        choices: [],
        answer: null,
        explanation: "A product of a number and an integer.",
        page: 2,
        scene: 2,
        startMs: 6000,
      },
    ];
    const submissions = [];
    let files = 0;
    let practiceReads = 0;
    let translations = 0;
    let statusReads = 0;
    await page.route("**/v1/documents", (r) => r.fulfill({ json: [note] }));
    await page.route("**/v1/documents/notes/status", (r) => {
      assert.equal(r.request().method(), "GET");
      if (++statusReads === 1) return r.abort("connectionreset");
      return r.fulfill({ json: { status: "ready" } });
    });
    await page.route("**/v1/documents/notes", (r) =>
      r.fulfill({
        json: {
          ...note,
          status: statusReads ? "ready" : "running",
          pages,
          concepts: statusReads ? concepts : [],
        },
      }),
    );
    await page.route("**/v1/documents/notes/file", (r) => {
      files++;
      return r.fulfill({ contentType: "application/pdf", body: pdf });
    });
    await page.route("**/v1/jobs", (r) =>
      r.fulfill({ json: { items: [job], cursor: null } }),
    );
    await page.route("**/v1/jobs/generate", (r) => {
      submissions.push(r.request().postDataJSON());
      return r.fulfill({
        status: 422,
        json: { detail: "Captured test submission" },
      });
    });
    // A media outage must not prevent studying the existing questions.
    await page.route("**/v1/jobs/lesson/lesson.mp4", (r) =>
      r.fulfill({ status: 503 }),
    );
    await page.route("**/v1/jobs/lesson/practice", (r) => {
      practiceReads++;
      return r.fulfill({ json: { items, languages: { "gu-IN": "ગુજરાતી" } } });
    });
    await page.route("**/v1/jobs/lesson/practice/translation", (r) => {
      translations++;
      assert.equal(r.request().method(), "POST");
      assert(r.request().headers()["idempotency-key"]);
      assert.deepEqual(r.request().postDataJSON(), {
        concept: "c1",
        language: "gu-IN",
      });
      return r.fulfill({
        json: {
          question: "કઈ સંખ્યા બેકી છે?",
          choices: ["બે", "ત્રણ"],
          explanation: "બે એ બે વડે વિભાજ્ય છે.",
          terms: [{ original: "even", translated: "બેકી" }],
        },
      });
    });
    await page.route("**/v1/jobs/lesson/sources", (r) =>
      r.fulfill({
        json: {
          document: note.id,
          title: note.title,
          scenes: [
            {
              number: 1,
              startMs: 0,
              endMs: 6000,
              concepts: [
                {
                  id: "c1",
                  title: "First",
                  evidence: [{ page: 1, quote: pages[0].text }],
                },
              ],
            },
          ],
        },
      }),
    );
    const button = (name) =>
      page.getByRole("button", { name, exact: typeof name === "string" });
    const rendered = (n) =>
      page.getByRole("img", { name: "PDF page " + n, exact: true });
    const fits = (locator) =>
      locator.evaluate((el) => el.scrollWidth <= el.clientWidth);
    await page.setViewportSize({ width: 320, height: 568 });
    await page.goto(studio.url());
    await button("Attach PDF").click();
    await button(/Patterns.pdf/).click();
    await rendered(1).waitFor();
    const jump = page.getByLabel("Go to page");
    await jump.fill("6");
    await jump.press("Enter");
    await rendered(6).waitFor();
    assert(await button("Next page").isDisabled());
    const fit = await rendered(6).boundingBox();
    await button("Enlarge PDF").click();
    assert((await rendered(6).boundingBox()).width > fit.width);
    await button("Fit page width").click();
    await jump.fill("7");
    await jump.press("Enter");
    assert(await jump.evaluate((el) => el.validity.rangeOverflow));
    await jump.press("Escape");
    assert.equal(await jump.inputValue(), "6");
    await button("Key concepts").click();
    const outline = page.locator('dialog div[tabindex="0"]');
    assert(await fits(outline));
    await button("Page 6").click();
    assert.equal(statusReads, 2);
    await rendered(6).waitFor();
    await button("Key concepts").click();
    assert(await outline.evaluate((el) => el.scrollTop > 0));
    assert.equal(files, 1);
    await button("Attach notes").click();
    const first = page.getByLabel("First page");
    const last = page.getByLabel("Last page");
    await page.waitForFunction(
      () => document.activeElement === document.querySelector("form"),
    );
    assert.equal(await page.evaluate(() => window.scrollY), 0);
    await first.fill("1");
    await first.press("Enter");
    assert(await last.evaluate((el) => document.activeElement === el));
    await last.fill("2");
    await last.press("Enter");
    await page.getByText(/^Choose concepts/).click();
    const options = page.getByRole("checkbox");
    assert.equal(await options.count(), 2);
    assert(
      await options
        .last()
        .evaluate(
          (el) => el.parentElement.scrollWidth <= el.parentElement.clientWidth,
        ),
    );
    await options.first().check();
    await first.fill("2");
    await page.getByText("Outside range").waitFor();
    assert(await button("Generate video").isDisabled());
    await button("All pages").click();
    assert.equal(await options.count(), 6);
    assert.equal(submissions.length, 0);
    const notice = page.getByText(/sends selected PDF excerpts to Cerebras/);
    // The default author receives selected excerpts even before a preference save.
    await notice.waitFor();
    assert.equal(
      await button("Generate video").getAttribute("aria-describedby"),
      await notice.getAttribute("id"),
    );
    assert.equal(submissions.length, 0);
    const picker = await openModelSettings(page);
    await picker.click();
    await page.getByRole("option", { name: /DeepSeek/ }).click();
    await saveAndReturn(page);
    assert.equal(await notice.count(), 0);
    await page.locator("textarea").press("Enter");
    await page.getByText("Captured test submission").waitFor();
    assert.equal(submissions.length, 1);
    assert.equal(submissions[0].model, "deepseekv4.1-flash-1017-interactive");
    assert.deepEqual(submissions[0].study, {
      document: note.id,
      mode: "overview",
      concepts: ["c1"],
    });
    await button("Detach notes").click();
    await button("Open navigation").click();
    await button(/^Patterns\. Status/).click();
    await button("Retry playback").waitFor();
    // Older saved lessons also omit the generation details in chat.
    const response = page.getByRole("group", { name: "Lesson response" });
    assert.doesNotMatch(await response.innerText(), /Sarvam 105B|P-Image-2/);
    await button("Practice").click();
    await button(/Three/).click();
    const feedback = page
      .getByRole("region", { name: "Lesson practice" })
      .getByRole("status");
    await feedback.waitFor();
    await page.waitForFunction(
      () =>
        document.activeElement?.querySelector('[role="status"]') &&
        document.activeElement !== document.body,
    );
    assert(
      await feedback.evaluate((el) => {
        const r = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(r.left + 8, r.bottom - 8));
      }),
    );
    assert(await button("Replay explanation").isDisabled());
    // Playback failed, but translating the saved question needs no media.
    const language = page.getByLabel("Practice language");
    await language.selectOption("gu-IN");
    await button("Translate this question").click();
    await page.getByText("કઈ સંખ્યા બેકી છે?", { exact: true }).waitFor();
    await page.getByText("બેકી", { exact: true }).waitFor();
    assert.equal(await button(/ત્રણ/).getAttribute("aria-pressed"), "true");
    await language.selectOption("");
    assert.equal(await button(/Three/).getAttribute("aria-pressed"), "true");
    await language.selectOption("gu-IN");
    await page.getByText("કઈ સંખ્યા બેકી છે?", { exact: true }).waitFor();
    await language.selectOption("");
    assert.equal(translations, 1);
    await button("Sources").click();
    await button("Page 1").click();
    await rendered(1).waitFor();
    await button("Close source page").click();
    assert(
      await button("Page 1").evaluate((el) => el === document.activeElement),
    );
    await button("Practice").click();
    await button("Next question").click();
    await button("Show answer").click();
    await button("I knew it").click();
    await button("See results").click();
    await button("Retry missed concepts").click();
    await button(/Two/).click();
    await button("See results").click();
    await page.getByText("1 of 1 correct", { exact: true }).waitFor();
    await button("Continue studying these notes").click();
    assert.equal(await page.getByLabel("Study mode").inputValue(), "deep");
    await page.getByText(/^Study by chapter/).click();
    assert.equal(
      await button(/^Choose chapter 2 /).getAttribute("aria-pressed"),
      "true",
    );
    assert.equal(practiceReads, 1);
    assert.equal(submissions.length, 1);
  } finally {
    await page.close();
  }
}
