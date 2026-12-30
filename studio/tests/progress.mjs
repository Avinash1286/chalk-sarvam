import assert from "node:assert/strict";
import { coachFlow } from "./coach.mjs";
import { coachJumpFlow } from "./coachJump.mjs";

// Called only on the isolated, offline student account. All cards use the
// real owner session, gateway and Convex, including outcomes from prior checks.
export async function progressFlow(page, button, screenshot, items) {
  const base = new URL(page.url()).origin;
  const video = page.locator("video");
  const read = async () => {
    const response = await page.request.get(base + "/v1/revision");
    assert.equal(response.status(), 200);
    return (await response.json()).items;
  };
  await button("Make flashcards").click();
  await button("Open My learning").waitFor();
  await button("Pause & review").click();
  const position = await video.evaluate((v) => v.currentTime);
  await button("Save this doubt").click();
  await button("Open My learning").click();
  await page.getByRole("heading", { name: "My learning" }).waitFor();
  const cards = await read();
  const second = cards.filter((card) => card.job === items[1].id);
  assert.equal(
    cards.filter((card) => card.job === items[0].id && card.kind === "practice")
      .length,
    2,
  );
  for (const kind of [
    "identify",
    "match",
    "sequence",
    "predict",
    "doubt",
    "teachback",
    "scene",
  ]) {
    assert.ok(
      second.some((card) => card.kind === kind),
      kind,
    );
  }
  // Two explanations in the lesson and one on the live tutor canvas share a card.
  assert.equal(second.find((card) => card.kind === "teachback").attempts, 3);
  assert.equal(second.find((card) => card.kind === "predict").attempts, 2);
  assert.ok(!JSON.stringify(cards).includes("The arrow"));
  await button(/^Saved doubts\s*1$/).click();
  await button("Focus mode").click();
  await button("Exit focus mode").waitFor();
  await page.keyboard.press("Escape");
  await button("Exit focus mode").waitFor({ state: "hidden" });
  await button("Focus mode").waitFor();

  // Wait for the physical turn as well as the accessible side. A fixed delay
  // would race the animation on a busy machine or in reduced-motion mode.
  async function checkSide(back) {
    await button(back ? "I remembered" : "Reveal answer").waitFor();
    await page.waitForFunction((back) => {
      const turn = document.querySelector(".learn-turn");
      if (!turn) return false;
      const matrix = new DOMMatrixReadOnly(getComputedStyle(turn).transform);
      return (back ? -matrix.m33 : matrix.m33) > 0.999;
    }, back);
    const turn = page.locator(".learn-turn");
    assert.equal(
      await turn.locator('.learn-face[aria-hidden="true"]').count(),
      1,
    );
    const active = turn.locator('.learn-face[aria-hidden="false"]');
    assert.equal(await active.count(), 1);
    return active.innerText();
  }
  const front = await checkSide(false);
  const surface = page.locator("button.learn-flip-surface");
  await surface.click();
  assert.notEqual(await checkSide(true), front);
  await surface.press("Space");
  assert.equal(await checkSide(false), front);
  const saved = second.find((card) => card.kind === "doubt");
  assert.deepEqual(
    (await read()).find((card) => card.id === saved.id),
    saved,
  );
  await button("Reveal answer").click();
  await checkSide(true);
  const still = page.getByLabel(/^Original lesson frame at/);
  await still.waitFor({ state: "visible" });
  assert.ok(
    await still.evaluate(
      (v, time) => v.paused && v.muted && Math.abs(v.currentTime - time) < 0.05,
      position,
    ),
  );
  await button("Again in 10 min").click();
  await page.getByText(/^Next review /).waitFor();
  await page.reload();
  await coachFlow(page, button);
  await coachJumpFlow(page, button, items[1]);
  await button(/^Saved doubts\s*1$/).click();
  await page.getByText(/0 of 1 recalled or correct/).waitFor();
  const [doubt] = (await read()).filter((card) => card.kind === "doubt");
  assert.equal(doubt.due - doubt.updatedAt, 600_000);
  await page.setViewportSize({ width: 390, height: 844 });
  await screenshot("my-learning");
  assert.ok(
    await page
      .getByRole("region", { name: "Revision" })
      .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
  );
  await page.setViewportSize({ width: 1365, height: 768 });
  await button("Revisit lesson").click();
  await page.waitForFunction((expected) => {
    const v = document.querySelector("video");
    return (
      v &&
      v.paused &&
      !v.seeking &&
      v.readyState > 0 &&
      Math.abs(v.currentTime - expected) < 0.05
    );
  }, position);
  assert.equal(await video.getAttribute("src"), items[1].url);
}
