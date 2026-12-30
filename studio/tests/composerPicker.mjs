import assert from "node:assert/strict";

export function composerPicker(page, name) {
  return page
    .getByRole("form", { name: "Lesson composer" })
    .getByRole("combobox", { name, exact: true });
}

export async function chooseComposerOption(picker, value) {
  await picker.click();
  // The list is portalled outside the form. Use the stored code or seconds
  // so translated labels and shortened trigger text can vary independently.
  const code = String(value);
  await picker
    .page()
    .getByRole("listbox")
    .locator(`[role="option"][data-option-value=${JSON.stringify(code)}]`)
    .click();
  assert.equal(await picker.getAttribute("data-option-value"), code);
}

export async function checkComposerPickers(page) {
  const language = composerPicker(page, "Lesson language");
  const duration = composerPicker(page, "Target length");
  const menu = page.getByRole("listbox");
  await language.click();
  const hindi = menu.getByRole("option", { name: /Hindi/ });
  assert.equal(await hindi.locator("small").innerText(), "हिन्दी");
  await language.press("h");
  assert.equal(
    await language.getAttribute("aria-activedescendant"),
    await hindi.getAttribute("id"),
  );
  await language.press("Escape");
  assert.equal(await menu.count(), 0);
  assert.equal(await language.getAttribute("data-option-value"), "en-IN");
  await language.press("End");
  await language.press("Enter");
  assert.equal(await language.innerText(), "Hindi");
  await language.click();
  assert.equal(await hindi.getAttribute("aria-selected"), "true");
  await duration.click();
  assert.equal(await menu.count(), 1);
  assert.equal(await menu.getAttribute("aria-label"), "Target length options");
  await duration.press("ArrowDown");
  await duration.press("Enter");
  assert.equal(await duration.innerText(), "2 min");
  await duration.click();
  // The open menu may cover the center of the textarea. Exercise a real
  // outside click in its exposed upper-left corner.
  const question = page.getByLabel("Lesson question");
  await question.click({ position: { x: 12, y: 12 } });
  assert.equal(await menu.count(), 0);
  assert(await question.evaluate((field) => field === document.activeElement));
  await chooseComposerOption(language, "en-IN");
  await chooseComposerOption(duration, 60);
}
