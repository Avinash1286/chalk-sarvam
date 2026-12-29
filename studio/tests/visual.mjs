import assert from "node:assert/strict";

// Compare with the held frame in Chrome, without uploading lesson pixels.
export async function verifyHeldFrame(target) {
  assert.ok(
    await target.evaluate((canvas) => {
      const frame = document.querySelector("video");
      if (
        !frame.videoWidth ||
        frame.videoWidth !== canvas.width ||
        frame.videoHeight !== canvas.height
      )
        return false;
      const copy = document.createElement("canvas");
      copy.width = frame.videoWidth;
      copy.height = frame.videoHeight;
      const ctx = copy.getContext("2d");
      ctx.drawImage(frame, 0, 0);
      const actual = canvas
        .getContext("2d")
        .getImageData(0, 0, canvas.width, canvas.height).data;
      const expected = ctx.getImageData(0, 0, copy.width, copy.height).data;
      return actual.every((byte, i) => expected[i] === byte);
    }),
  );
}

// The paused video is real. Use a known layout here to exercise every mode,
// including a deliberate miss, even when the test recording has no scene map.
export async function checkVisualPractice(page, reviewUrl, cue) {
  const lines = ["The seed opens.", "A root grows down.", "A shoot grows up."];
  const names = ["Seed", "Root", "Shoot"];
  const map = (route) =>
    route.fulfill({
      json: {
        ...cue,
        tutor: false,
        history: lines.slice(0, 2),
        phrase: lines[2],
        endMs: cue.atMs,
        regions: names.flatMap((label, i) => {
          const x = 0.05 + i * 0.3;
          return [
            {
              id: "g" + i,
              kind: "graphic",
              box: [x, 0.23, x + 0.23, 0.67],
              label: lines[i],
            },
            {
              id: "t" + i,
              kind: "text",
              box: [x, 0.74, x + 0.23, 0.84],
              label,
            },
          ];
        }),
      },
    });
  const previous = page.viewportSize();
  const button = (name) => page.getByRole("button", { name, exact: true });
  const dialog = page.getByRole("dialog", { name: "Visual practice" });
  const choice = (name) =>
    dialog
      .getByRole("group", { name: "Answer choices" })
      .getByRole("button", { name });
  const zone = (place) =>
    dialog.getByRole("button", { name: new RegExp("^Mark .*" + place + "$") });
  const next = async () => {
    await button("Check answer").click();
    await dialog.getByText("Correct", { exact: true }).waitFor();
    await button("Next exercise").click();
  };
  await page.route(reviewUrl, map);
  try {
    await button("Pause & review").click();
    const video = page.locator("video");
    const at = await video.evaluate((v) => v.currentTime);
    await button("Visual practice").click();
    await dialog.getByRole("heading", { name: /immediately after/ }).waitFor();
    await verifyHeldFrame(dialog.locator("canvas"));
    assert.ok(await button("Check answer").isDisabled());
    await choice(/seed opens/).press("Enter");
    await button("Check answer").click();
    await dialog.getByText("Here’s the answer").waitFor();
    assert.equal(await dialog.locator(".is-answer").count(), 1);
    assert.equal(await dialog.locator(".was-wrong").count(), 1);
    await button("Next exercise").click();

    await zone("right").click();
    await next();
    await page.setViewportSize({ width: 360, height: 740 });
    await zone("right").click();
    await button("Undo").click();
    assert.ok(await button("Check answer").isDisabled());
    await choice(/left/).press("Space");
    await zone("center").click();
    await zone("right").click();
    await next();

    assert.equal(await dialog.locator(".is-covered").count(), 3);
    for (let i = 0; i < 3; i++) {
      const name = await dialog.locator(".visual-status b").innerText();
      const place = ["left", "center", "right"][names.indexOf(name)];
      assert.ok(place);
      await zone(place).click();
    }
    assert.ok(await dialog.evaluate((d) => d.scrollWidth <= d.clientWidth + 1));
    await button("Check answer").click();
    assert.equal(await dialog.locator(".is-covered").count(), 0);
    await button("See results").click();
    await dialog.getByText("3 of 4 correct").waitFor();
    await button("Retry missed").click();
    await choice(/shoot grows/).click();
    await button("Check answer").click();
    await button("See results").click();
    await dialog.getByText("1 of 1 correct").waitFor();
    await button("Back to review").click();
    await button("Visual practice").click();
    await dialog.waitFor();
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });
    assert.equal(await video.count(), 1);
    assert.ok(
      await video.evaluate(
        (v, t) => v.paused && !v.controls && v.currentTime === t,
        at,
      ),
    );
    await button("Close review and stay paused").click();
  } finally {
    await page.unroute(reviewUrl, map);
    await page.setViewportSize(previous);
  }
}
