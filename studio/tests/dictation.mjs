import assert from "node:assert/strict";
import { coachVoice } from "./coachVoice.mjs";
import { chooseComposerOption, composerPicker } from "./composerPicker.mjs";

// Chrome supplies a synthetic input device. The API server is stubbed.
export async function checkDictation(page, session) {
  const button = (name) => page.getByRole("button", { name, exact: true });
  const start = button("Start voice input");
  const stop = button("Stop and transcribe");
  const cancel = button("Cancel voice input");
  const language = composerPicker(page, "Lesson language");
  const topic = page.locator("textarea");
  const transcript = "पानी की बूँदें कैसे बनती हैं?";
  const recordings = [];
  const jobs = [];
  const alerts = page.getByRole("alert");
  let reply = { json: { transcript } };
  await page
    .context()
    .grantPermissions(["microphone"], { origin: new URL(page.url()).origin });
  await page.addInitScript(() => {
    // Playwright's route interception misses direct AudioWorklet requests.
    // Load the exact built worklet through the test's offline asset route.
    const addModule = Worklet.prototype.addModule;
    Worklet.prototype.addModule = async function (url) {
      const response = await fetch(url);
      const uri = URL.createObjectURL(await response.blob());
      try {
        await addModule.call(this, uri);
      } finally {
        URL.revokeObjectURL(uri);
      }
    };
    const getAudio = navigator.mediaDevices.getUserMedia.bind(
      navigator.mediaDevices,
    );
    window.tracks = [];
    navigator.mediaDevices.getUserMedia = async (constraints) => {
      if (window.denyMic) throw new DOMException("Denied", "NotAllowedError");
      const stream = await getAudio(constraints);
      window.tracks.push(...stream.getTracks());
      return stream;
    };
  });
  await page.route("**/v1/dictation", async (route) => {
    recordings.push(route.request());
    await route.fulfill(reply);
  });
  await page.route("**/v1/jobs/generate", async (route) => {
    jobs.push(route.request().postDataJSON());
    await route.fulfill({
      status: 422,
      json: { detail: "Fixture submission received" },
    });
  });
  await page.reload();
  await topic.fill("My question");
  await chooseComposerOption(language, "hi-IN");
  await page.evaluate(() => (window.denyMic = true));
  await start.click();
  await alerts.filter({ hasText: /Allow microphone access/ }).waitFor();
  await page.evaluate(() => (window.denyMic = false));
  await start.click();
  await stop.waitFor();
  assert(await topic.isDisabled());
  assert(await language.isDisabled());
  assert(await composerPicker(page, "Target length").isDisabled());
  assert(await button("Attach PDF").isDisabled());
  await cancel.click();
  await start.waitFor();
  assert.equal(await topic.inputValue(), "My question");
  await start.click();
  await stop.waitFor();
  await button("New chat").click();
  await start.waitFor();
  assert.equal(await language.getAttribute("data-option-value"), "en-IN");
  assert.equal(recordings.length, 0);
  assert(
    await page.evaluate(
      () =>
        window.tracks.length === 2 &&
        window.tracks.every((t) => t.readyState === "ended"),
    ),
  );

  await button("Settings").click();
  await button("Scene images").click();
  await page.getByRole("combobox", { name: "Pruna image quality" }).click();
  await page.getByRole("option", { name: "Standard" }).click();
  await button("Narration").click();
  await page.getByRole("combobox", { name: "Lesson language" }).click();
  await page.getByRole("option", { name: /Hindi/ }).click();
  const voice = page.getByRole("combobox", { name: "Bulbul voice" });
  assert.equal(await voice.innerText(), "Guide");
  await voice.click();
  assert.equal(
    await page.getByRole("option", { name: /Artist|Guide/ }).count(),
    2,
  );
  assert.equal(await page.getByRole("option", { name: /Tutor/ }).count(), 0);
  await page.getByRole("option", { name: "Artist" }).click();
  await page.getByRole("combobox", { name: "Narration pace" }).click();
  await page.getByRole("option", { name: "slow" }).click();
  await button("Save preferences").click();
  await page.getByText("Preferences saved.").waitFor();
  assert.equal(session.settings.voice, "artist");
  assert.equal(session.settings.language, "hi-IN");
  await page.reload();
  assert.equal(await language.getAttribute("data-option-value"), "hi-IN");
  await topic.fill("My question");
  async function record() {
    await start.click();
    await page.getByText(/0:0[1-9] \/ 0:25/).waitFor();
    await stop.click();
    await start.waitFor();
  }
  reply = { status: 504, json: { detail: "Transcription timed out." } };
  await record();
  await page.getByText("Transcription timed out.").waitFor();
  assert.equal(await topic.inputValue(), "My question");
  assert.equal(recordings.length, 1);
  reply = { json: { transcript } };
  await record();
  assert.equal(await topic.inputValue(), "My question " + transcript);
  await page.getByText(/Check the transcript/).waitFor();
  assert.equal(jobs.length, 0);
  assert.equal(recordings.length, 2);
  assert.equal(
    new Set(recordings.map((r) => r.headers()["idempotency-key"])).size,
    2,
  );
  for (const request of recordings) {
    assert.equal(request.method(), "POST");
    assert.equal(request.headers()["x-chalk-language"], "hi-IN");
    assert.equal(request.headers()["x-chalk-request"], "studio-v1");
    assert.equal(request.headers()["content-type"], "audio/wav");
    assert.match(request.headers()["idempotency-key"], /^[0-9a-f-]{36}$/);
    const wav = request.postDataBuffer();
    assert.equal(wav.toString("ascii", 0, 4), "RIFF");
    assert.equal(wav.readUInt32LE(4), wav.length - 8);
    assert.equal(wav.toString("ascii", 8, 16), "WAVEfmt ");
    assert.equal(wav.readUInt16LE(20), 1);
    assert.equal(wav.readUInt16LE(22), 1);
    assert.equal(wav.readUInt32LE(24), 16000);
    assert.equal(wav.readUInt16LE(34), 16);
    assert.equal(wav.readUInt32LE(40), wav.length - 44);
    assert(wav.length > 32000 && wav.length <= 800044);
    assert(wav.subarray(44).some((v) => v !== 0));
  }
  await topic.fill(transcript);
  await page.getByText(/Check the transcript/).waitFor({ state: "hidden" });
  await button("Generate video").click();
  await page.getByText("Fixture submission received").waitFor();
  assert.equal(jobs.length, 1);
  assert.equal(jobs[0].topic, transcript.normalize("NFC"));
  assert.equal(jobs[0].language, "hi-IN");
  assert.equal(jobs[0].voice, "artist");
  assert.equal(jobs[0].pace, "slow");
  assert.equal(jobs[0].quality, "medium");
  assert.equal(jobs[0].model, session.config.default_model);
  assert.equal(
    session.settings.model ?? session.config.default_model,
    jobs[0].model,
  );
  await coachVoice(page, recordings, transcript);
  await start.click();
  await stop.waitFor();
}
