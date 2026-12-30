import assert from "node:assert/strict";
import { chooseComposerOption, composerPicker } from "./composerPicker.mjs";

export async function openModelSettings(page) {
  const button = (name) => page.getByRole("button", { name, exact: true });
  await button("Open navigation").click();
  await button("Settings").click();
  await button("Director").click();
  return page.getByRole("combobox", { name: "Explainer model" });
}

export async function saveAndReturn(page) {
  await page.getByRole("button", { name: "Save preferences" }).click();
  await page.getByText("Preferences saved.", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Back to studio" }).click();
}

// Use intercepted browser requests only. Simulate an uncertain POST and reload
// before retrying so the second submission must preserve both model and key.
export async function checkModels(studio, config) {
  const page = await studio.context().newPage();
  const attempts = [];
  let accepted;
  try {
    assert.equal(config.default_model, "inkling-2-small");
    // A tab left open on an earlier release must not pin its former default.
    await page.addInitScript(() => {
      sessionStorage.setItem(
        "chalk:student:model",
        "deepseekv4.1-flash-1017-interactive",
      );
    });
    const cerebrasChoice = "Qwen 3.8 27B · Cerebras";
    const button = (name) => page.getByRole("button", { name, exact: true });
    await page.route("**/v1/jobs", (route) =>
      route.fulfill({
        json: { items: accepted ? [accepted] : [], cursor: null },
      }),
    );
    await page.route("**/v1/jobs/lessonmodel", (route) =>
      route.fulfill({ json: accepted }),
    );
    await page.route("**/v1/jobs/generate", (route) => {
      const req = route.request();
      attempts.push({
        key: req.headers()["idempotency-key"],
        body: req.postDataJSON(),
      });
      if (attempts.length === 1) return route.fulfill({ status: 503 });
      accepted = {
        id: "lessonmodel",
        title: "How sound travels",
        status: "queued",
        details: attempts[0].body,
        createdAt: 1,
        updatedAt: 1,
        sceneEnds: [],
        segments: [],
      };
      return route.fulfill({ status: 202, json: { id: accepted.id } });
    });
    await page.setViewportSize({ width: 320, height: 568 });
    await page.goto(studio.url());
    const question = page.getByRole("textbox", { name: "Lesson question" });
    const duration = composerPicker(page, "Target length");
    const language = composerPicker(page, "Lesson language");
    for (const invalid of ["   ", "X\u0001Y", "a".repeat(2001)]) {
      await question.fill(invalid);
      assert(await button("Generate video").isDisabled());
    }
    for (const subject of ["DNA", "Pi", "雨", "AI", "ध्वनि"]) {
      await question.fill(subject);
      assert(await button("Generate video").isEnabled());
    }
    await question.fill("How does sound travel?");
    await chooseComposerOption(duration, 120);
    await chooseComposerOption(language, "hi-IN");
    const picker = await openModelSettings(page);
    assert.equal(
      await picker.getAttribute("data-option-value"),
      config.default_model,
    );
    assert.equal(await picker.innerText(), "Inkling 2 Small · Cerebras");
    await picker.press("c");
    const menu = page.getByRole("listbox", { name: "Explainer model options" });
    await menu.waitFor();
    assert.equal(await menu.getByRole("option").count(), config.models.length);
    const rows = menu.getByRole("option");
    assert.equal(
      await rows.nth(0).getAttribute("data-option-value"),
      "deepseekv4.1-flash-1017-interactive",
    );
    assert.equal(
      await rows.nth(1).getAttribute("data-option-value"),
      "qwen38-27b",
    );
    assert.equal(await menu.getByText("Reliable", { exact: true }).count(), 5);
    for (const { id, provider } of config.models) {
      if (provider === "cerebras")
        assert.equal(
          await menu
            .locator(`[data-option-value="${id}"]`)
            .getByText("Reliable", { exact: true })
            .count(),
          1,
        );
    }
    assert.equal(
      await menu.getByText("May be less reliable", { exact: true }).count(),
      2,
    );
    assert.match(await rows.nth(2).innerText(), /Cerebras · Default/);
    await picker.press("Enter");
    assert.equal(await picker.innerText(), "Inkling 2 Small · Cerebras");
    assert.equal(await page.locator("#notes-recipient").count(), 0);
    await picker.press("End");
    await menu.waitFor();
    assert.equal(
      await rows.last().getAttribute("data-option-value"),
      "glm5.3-flash",
    );
    await page.waitForFunction(() => {
      const active = document.querySelector(
        '[role="combobox"][aria-expanded="true"]',
      );
      const item = document.getElementById(
        active?.getAttribute("aria-activedescendant") ?? "",
      );
      if (!item || item.dataset.optionValue !== "glm5.3-flash") return false;
      const row = item.getBoundingClientRect();
      const box = item.closest('[role="listbox"]').getBoundingClientRect();
      return row.top >= box.top && row.bottom <= box.bottom;
    });
    assert(
      await menu.evaluate((el) => {
        const box = el.getBoundingClientRect();
        return (
          box.left >= 0 &&
          box.right <= innerWidth &&
          box.top >= 0 &&
          box.bottom <= innerHeight
        );
      }),
    );
    await picker.press("Enter");
    assert.equal(await picker.innerText(), "GLM 5.3 Flash");
    await picker.click();
    await menu.getByRole("option", { name: /Qwen 3.8 27B Cerebras/ }).click();
    assert.equal(await picker.innerText(), cerebrasChoice);
    await saveAndReturn(page);
    assert.equal(await question.inputValue(), "How does sound travel?");
    assert.equal(await duration.getAttribute("data-option-value"), "120");
    assert.equal(await language.getAttribute("data-option-value"), "hi-IN");
    assert(
      await page
        .getByRole("form", { name: "Lesson composer" })
        .evaluate((el) => el.scrollWidth <= el.clientWidth),
    );
    await page.reload();
    await openModelSettings(page);
    assert.equal(await picker.innerText(), cerebrasChoice);
    await button("Back to studio").click();
    await chooseComposerOption(language, "hi-IN");
    await chooseComposerOption(duration, 120);
    await question.fill("How does sound travel?");
    await button("Generate video").click();
    await button("Check submission").waitFor();
    await openModelSettings(page);
    assert(await picker.isDisabled());
    await page.reload();
    await openModelSettings(page);
    assert.equal(await picker.innerText(), cerebrasChoice);
    assert(await picker.isDisabled());
    await button("Back to studio").click();
    await button("Check submission").click();
    await page.getByLabel("Video progress").waitFor();
    assert.equal(attempts.length, 2);
    assert(attempts[0].key);
    assert.deepEqual(attempts[0], attempts[1]);
    assert.equal(attempts[0].body.language, "hi-IN");
    assert.equal(attempts[0].body.seconds, 120);
    assert.equal(attempts[0].body.voice, "guide");
    assert.equal(attempts[0].body.model, "qwen-3.8-27b");
    await openModelSettings(page);
    await picker.click();
    await menu.getByRole("option", { name: /Qwen 3.8 27B Sarvam/ }).click();
    assert.equal(await picker.innerText(), "Qwen 3.8 27B · Sarvam");
    assert.equal(await picker.getAttribute("data-option-value"), "qwen38-27b");
    await saveAndReturn(page);
    // Settings affect future lessons only. Keep provider metadata out of chat.
    await page.getByLabel("Video progress").waitFor();
    assert.equal(accepted.details.model, "qwen-3.8-27b");
    const response = page.getByRole("group", { name: "Lesson response" });
    assert.doesNotMatch(
      await response.innerText(),
      /Qwen|P-Image-2|Hindi|Guide|2:00/,
    );
    assert.equal(await language.getAttribute("data-option-value"), "hi-IN");
    assert.equal(await duration.getAttribute("data-option-value"), "120");
  } finally {
    await page.close();
  }
}
