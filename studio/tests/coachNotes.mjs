import assert from "node:assert/strict";

// Called inside coachFlow after reset. Reuse the signed-in learner and the
// empty history handler. Only the sample PDF and two turn replies are fixtures.
export async function notesFlow(page, button) {
  const base = new URL("/v1/", page.url()).href;
  const id = "study-sample";
  const library = base + "documents";
  const outline = base + "coach/notes/" + id;
  const turn = base + "coach/turn";
  const prompt = "Explain page 2 of my notes.";
  const answer =
    "The two pieces each cover half of the original square (page 2).";
  const next = "Give me a new question.";
  const followup = "What would happen if you halved both pieces again?";
  const concepts = [
    {
      id: "c1",
      title: "One whole",
      summary: "Start with a square.",
      pages: [1],
      prerequisites: [],
    },
    {
      id: "c2",
      title: "Two halves",
      summary: "Cut through the middle.",
      pages: [2],
      prerequisites: [],
    },
  ];
  const evidence = {
    pages: 2,
    totalConcepts: 2,
    concepts: concepts.slice(1),
    lessons: [],
  };
  const sent = [];
  const unexpected = [];
  let previews = 0;
  const matches = ({ href }) =>
    href === library ||
    href.startsWith(library + "/" + id) ||
    href === outline ||
    href === turn;
  const handler = (route) => {
    const req = route.request();
    if (req.method() === "GET" && req.url() === library)
      return route.fulfill({
        json: [
          {
            id,
            title: "Sharing shapes.pdf",
            status: "ready",
            pages: 2,
            createdAt: 1,
          },
          {
            id: "not-ready",
            title: "Still analysing.pdf",
            status: "running",
            pages: 4,
            createdAt: 2,
          },
        ],
      });
    if (req.method() === "GET" && req.url() === outline) {
      previews++;
      return route.fulfill({ json: { ...evidence, concepts } });
    }
    if (req.method() !== "POST" || req.url() !== turn) {
      unexpected.push(req.url());
      return route.abort();
    }
    sent.push(req.postDataJSON());
    const events = [
      ...(sent.length === 1 ? [{ type: "notes", evidence }] : []),
      { type: "text", text: sent.length === 1 ? answer : followup },
      { type: "done" },
    ];
    return route.fulfill({
      contentType: "application/x-ndjson",
      body: events.map((item) => JSON.stringify(item) + "\n").join(""),
    });
  };
  const field = page.getByLabel("Ask your learning coach", { exact: true });
  const sources = page
    .locator("summary")
    .filter({ hasText: /Sources for your question/ });
  await page.route(matches, handler);
  try {
    await page.reload();
    await button("My learning").click();
    await button("Use my notes").click();
    await button(/Sharing shapes\.pdf/).waitFor();
    assert.equal(await button(/Still analysing\.pdf/).count(), 0);
    assert.equal(previews, 0);
    await button(/Sharing shapes\.pdf/).click();
    await page
      .locator("summary")
      .filter({ hasText: /Preview outline/ })
      .click();
    await button("Page 1").waitFor();
    await button("Page 2").waitFor();
    assert.equal(previews, 1);
    assert.equal(sent.length, 0);
    await field.fill(prompt);
    await button("Send to coach").click();
    await page.getByText(answer, { exact: true }).waitFor();
    await sources.waitFor();
    assert.equal(sent[0].documentId, id);
    assert.equal(sent[0].message, prompt);
    assert.match(sent[0].today, /^\d{4}-\d{2}-\d{2}$/);
    if (!(await button("Page 2").isVisible())) await sources.click();
    await button("Page 2").waitFor();
    assert.equal(await button("Page 1").count(), 0);
    await button("Remove notes from coach").click();
    await button("Use my notes").waitFor();
    assert.equal(await sources.count(), 0);
    await field.fill(next);
    await button("Send to coach").click();
    await page.getByText(followup, { exact: true }).waitFor();
    assert.equal(sent.length, 2);
    assert.equal(sent[1].message, next);
    assert.ok(
      !Object.hasOwn(sent[1], "documentId"),
      "Detached notes stayed in the request",
    );
    assert.deepEqual(
      unexpected,
      [],
      "Preview must not fetch original PDF bytes",
    );
  } finally {
    await page.unroute(matches, handler);
  }
  await page.reload();
  await button("My learning").click();
  await field.waitFor();
  assert.equal(await page.getByText(answer, { exact: true }).count(), 0);
  assert.equal(await button("Remove notes from coach").count(), 0);
  console.log(
    "Chrome verified explicit PDF selection, scoped citations, detach and clean reload.",
  );
}
