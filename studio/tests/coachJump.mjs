import assert from "node:assert/strict";

// Mock the recommendation only. Chrome fetches the actual lesson and its signed-in cue.
export async function coachJumpFlow(page, button, item) {
  const url = new URL("/v1/coach", page.url()).href;
  const pattern = ({ href }) => href === url || href === url + "/turn";
  let kind = "ask";
  const atMs = 3200;
  const routeCoach = (route) => {
    if (route.request().method() === "GET")
      return route.fulfill({
        json: { enabled: true, history: [], profile: null },
      });
    const events = [
      { type: "text", text: "Try this moment." },
      { type: "action", kind, job: item.id, atMs, title: "example" },
      { type: "done" },
    ];
    return route.fulfill({
      contentType: "application/x-ndjson",
      body: events.map((event) => JSON.stringify(event) + "\n").join(""),
    });
  };
  let tutorRequests = 0;
  const countTutor = (request) => {
    if (
      request.method() === "POST" &&
      new URL(request.url()).pathname.endsWith("/tutor")
    )
      tutorRequests++;
  };
  await page.route(pattern, routeCoach);
  page.on("request", countTutor);
  try {
    for (const [mode, action, region] of [
      ["ask", "Ask about this moment", "Live tutor"],
      ["teach", "Teach this back", "Teach back"],
    ]) {
      kind = mode;
      await page
        .getByLabel("Ask your learning coach", { exact: true })
        .fill("Help me review.");
      await button("Send to coach").click();
      const cue = page.waitForResponse((r) =>
        new URL(r.url()).pathname.endsWith("/jobs/" + item.id + "/context"),
      );
      await button(action).click();
      const response = await cue;
      assert.equal(response.status(), 200);
      assert.equal(
        new URL(response.url()).searchParams.get("atMs"),
        String(atMs),
      );
      await page.getByRole("region", { name: region, exact: true }).waitFor();
      const video = page.locator("video").first();
      assert.equal(await video.getAttribute("src"), item.url);
      assert.ok(
        await video.evaluate(
          (v, t) =>
            v.paused &&
            !v.controls &&
            !v.seeking &&
            Math.abs(v.currentTime * 1000 - t) < 0.5,
          atMs,
        ),
      );
      await button(
        mode === "ask"
          ? "Return to paused video"
          : /^Close (?:review )?and stay paused$/,
      ).click();
      assert.ok(await video.evaluate((v) => v.paused && v.controls));
      await button("My learning").click();
    }
    assert.equal(tutorRequests, 0);
    console.log(
      "Chrome coach opened Ask Chalk and Teach back at the source frame without a paid turn.",
    );
  } finally {
    page.off("request", countTutor);
    await page.unroute(pattern, routeCoach);
  }
}
