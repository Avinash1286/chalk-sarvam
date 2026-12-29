// Run after npm run build. Every request, including navigation, stays in this test.
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { checkDictation } from "./dictation.mjs";
import { checkModels } from "./models.mjs";
import { checkChapterRetry } from "./paths.mjs";
import { checkStudy } from "./study.mjs";
import { checkComposerPickers } from "./composerPicker.mjs";

const base = "https://studio.invalid";
const session = {
  user: { id: "student", display_name: "Student" },
  config: {
    generation_enabled: false,
    default_model: "inkling-2-small",
    models: [
      { id: "sarvam-105b", name: "Sarvam 105B", provider: "sarvam" },
      { id: "glm5.3-flash", name: "GLM 5.3 Flash", provider: "sarvam" },
      {
        id: "deepseekv4.1-flash-1017-interactive",
        name: "DeepSeek V4.1 Flash 1017 Interactive",
        provider: "sarvam",
      },
      { id: "qwen38-27b", name: "Qwen 3.8 27B", provider: "sarvam" },
      { id: "inkling-2-small", name: "Inkling 2 Small", provider: "cerebras" },
      { id: "gpt-oss-120b", name: "GPT-OSS 120B", provider: "cerebras" },
      { id: "qwen-3.8-27b", name: "Qwen 3.8 27B", provider: "cerebras" },
    ],
    languages: [
      {
        code: "en-IN",
        name: "English",
        native_name: "English",
        default_voice: "tutor",
      },
      {
        code: "hi-IN",
        name: "Hindi",
        native_name: "हिन्दी",
        default_voice: "guide",
      },
    ],
    voices: [
      { id: "tutor", name: "Tutor", language: "en-IN" },
      { id: "guide", name: "Guide", language: "hi-IN" },
      { id: "artist", name: "Artist", language: "hi-IN" },
    ],
    qualities: ["high", "medium"],
    paces: ["slow", "normal", "brisk"],
    durations: [30, 60, 120],
  },
  settings: {
    revision: 0,
    seconds: 60,
    language: "en-IN",
    voice: "tutor",
    quality: "high",
    pace: "normal",
  },
};
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--use-fake-device-for-media-stream"],
});
try {
  const context = await browser.newContext({ serviceWorkers: "block" });
  context.setDefaultTimeout(8000);
  const gate = Promise.withResolvers();
  const calls = [];
  const errors = [];
  const attempts = new Map();
  let mode = "unknown";
  let signedIn = false;
  context.on("page", (p) => p.on("pageerror", (e) => errors.push(e.message)));
  await context.route("**/*", async (route) => {
    const req = route.request();
    const { origin, pathname } = new URL(req.url());
    if (origin !== base) return route.abort();
    if (
      /^\/(assets\/[\w.-]+|favicon\.svg|voice-capture\.js)?$/.test(pathname)
    ) {
      const file = pathname === "/" ? "/index.html" : pathname;
      return route.fulfill({
        path: fileURLToPath(new URL("../dist" + file, import.meta.url)),
      });
    }
    const key = req.method() + " " + pathname;
    calls.push(key);
    switch (key) {
      case "GET /v1/auth/config":
        await gate.promise;
        return route.fulfill({ json: { mode } });
      case "GET /v1/session":
        return signedIn
          ? route.fulfill({ json: session })
          : route.fulfill({ status: 401 });
      case "PUT /v1/settings": {
        assert.ok(signedIn);
        const draft = req.postDataJSON();
        assert.equal(draft.revision, session.settings.revision);
        session.settings = { ...draft, revision: draft.revision + 1 };
        return route.fulfill({ json: session.settings });
      }
      case "GET /v1/auth/start":
      case "GET /v1/auth/logout":
        signedIn = pathname.endsWith("/start");
        return route.fulfill({
          contentType: "text/html",
          body: signedIn
            ? '<script>location.replace("/?signin=success")</script>'
            : '<script>location.replace("/")</script>',
        });
      case "POST /v1/session":
        assert.equal(mode, "local");
        signedIn = true;
        return route.fulfill({ status: 204 });
      case "DELETE /v1/session":
        signedIn = false;
        return route.fulfill({ status: 204 });
      case "POST /v1/jobs/lesson/revision": {
        assert.ok(signedIn);
        const id = req.headers()["idempotency-key"];
        assert.ok(id && !attempts.has(id));
        attempts.set(id, req.postDataJSON());
        return route.fulfill({ json: { saved: true } });
      }
      case "GET /v1/jobs":
        return route.fulfill({ json: { items: [], cursor: null } });
      default:
        errors.push(key);
        return route.abort();
    }
  });

  const page = await context.newPage();
  const button = (name, tab = page) =>
    tab.getByRole("button", { name, exact: true });
  const start = "Continue to sign in";
  await page.goto(base);
  await page.getByRole("status").waitFor();
  assert.equal(await page.locator("input").count(), 0);
  gate.resolve();
  await button("Try again").waitFor();
  assert.equal(await page.locator("input").count(), 0);
  mode = "cognito";
  await button("Try again").click();
  await button(start).waitFor();

  for (const outcome of ["denied", "failed", "success"]) {
    await page.goto(base + "/?signin=" + outcome + "&keep=1#help");
    await button(start).waitFor();
    assert.equal(page.url(), base + "/?keep=1#help");
    assert.match(
      await page.getByRole("alert").innerText(),
      outcome === "denied" ? /invited account/ : /try again/i,
    );
    assert.equal(await page.locator("input").count(), 0);
  }
  const other = await context.newPage();
  await other.goto(base);
  await button(start, other).waitFor();
  const reads = () => calls.filter((key) => key === "GET /v1/session").length;
  const before = reads();
  await button(start).click();
  for (const tab of [page, other]) await button("Sign out", tab).waitFor();
  assert.equal(page.url(), base + "/");
  assert.equal(reads(), before + 2);
  assert(!calls.includes("POST /v1/session"));
  await Promise.all([
    page.waitForURL(base + "/v1/auth/logout", { waitUntil: "commit" }),
    button("Sign out").click(),
  ]);
  await page.waitForURL(base + "/");
  for (const tab of [page, other]) await button(start, tab).waitFor();
  assert.deepEqual(
    calls.filter((key) => key.includes("logout") || key.startsWith("DELETE")),
    ["DELETE /v1/session", "GET /v1/auth/logout"],
  );
  await other.close();
  mode = "local";
  await page.reload();
  await page.getByLabel("Username").fill("Student");
  await page.getByLabel("Password").fill("fixture-password");
  await button("Sign in").click();
  await button("Start voice input").waitFor();
  assert(await button("Start voice input").isDisabled());
  const composer = page.getByRole("form", { name: "Lesson composer" });
  await composer.getByRole("textbox", { name: "Lesson question" }).waitFor();
  await composer.getByLabel("Lesson language").waitFor();
  await composer.getByLabel("Target length").waitFor();
  assert.equal(await composer.getByRole("combobox").count(), 2);
  await checkComposerPickers(page);
  await button("Attach PDF").waitFor();
  await button("Generate video").waitFor();
  assert.equal(await composer.getByRole("button").count(), 3);
  assert.doesNotMatch(await composer.innerText(), /Pruna|Tutor|Options/);
  assert.doesNotMatch(
    await page.locator("body").innerText(),
    /Type or speak a question|Whiteboard scenes|Synced narration|Downloadable MP4|Topic or question for your explainer video/,
  );
  await button("Settings").click();
  await button("Director").click();
  assert(
    await page.getByRole("combobox", { name: "Explainer model" }).isDisabled(),
  );
  await button("Back to studio").click();
  session.config.generation_enabled = true;
  const initialSettings = session.settings;
  await checkChapterRetry(page, session);
  await checkModels(page, session.config);
  session.settings = initialSettings;
  await checkStudy(page, session.settings);
  session.settings = initialSettings;
  await checkDictation(page, session);
  await button("Sign out").click();
  await button("Sign in").waitFor();
  assert.equal(calls.filter((key) => key.endsWith("auth/logout")).length, 1);
  assert.deepEqual(
    [...attempts.values()],
    [
      { kind: "practice", atMs: 0, concept: "c1", result: "again" },
      { kind: "practice", atMs: 6000, concept: "c2", result: "known" },
      { kind: "practice", atMs: 0, concept: "c1", result: "known" },
    ],
  );
  assert.deepEqual(errors, []);
  console.log(
    "Chrome sign-in, callback, cross-tab session, model picker, PDF study, practice, dictation, language settings and logout checks passed.",
  );
} finally {
  await browser.close();
}
