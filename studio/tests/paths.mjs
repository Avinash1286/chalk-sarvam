import assert from "node:assert/strict";

export async function pathFlow(page, button, screenshot) {
  const base = new URL(page.url()).origin;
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
  await page.getByLabel("Path language").selectOption("en-IN");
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
  assert.equal(await button("Generate video").count(), 3);
  await button("Check what I know").click();
  await button("I’m not sure").click();
  await page.getByText("Review this idea").waitFor();
  await button("Next question").click();
  await button("One half").click();
  await page.getByText("Correct", { exact: true }).waitFor();
  await button("Back to chapters").click();
  await button("Mark complete").nth(1).click();
  await button("Try a new example").click();
  await button("Two").click();
  await page.getByText("Practice · 1 of 1 correct").waitFor();
  await page.getByText("1 of 3 complete").waitFor();
  await page.reload();
  await button("Learning paths").click();
  await button(/Fractions by sharing/).click();
  await button("Mark incomplete").waitFor();
  await page.getByText("Predictions · 1 of 2 correct").waitFor();
  await page.getByText("Practice · 1 of 1 correct").waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await screenshot("chapter-map");
  assert.ok(
    await page
      .getByRole("region", { name: "Learning paths" })
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  );
  await page.setViewportSize({ width: 1365, height: 768 });
  assert.deepEqual(posts, [base + "/v1/paths"]);
  const [generated] = await Promise.all([
    page.waitForResponse(path + "/chapters/0/generate"),
    button("Generate video").first().click(),
  ]);
  assert.equal(generated.status(), 202);
  const job = await generated.json();
  await button("Delete").waitFor();
  await button("Learning paths").click();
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
