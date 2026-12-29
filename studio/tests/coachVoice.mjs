import assert from "node:assert/strict";

// Reuse checkDictation's synthetic Chrome audio device, offline worklet and
// /dictation handler. No live microphone or private coach service is involved.
export async function coachVoice(page, recordings, transcript) {
  const calls = [];
  const proposal = "बादल कैसे बनते हैं? एक ठंडे गिलास से शुरुआत करें।";
  const path = /^\/v1\/(coach(?:\/turn)?|revision|paths|briefing|documents)$/;
  const match = (url) => path.test(url.pathname);
  const intercept = async (route) => {
    const req = route.request();
    if (req.method() === "POST") {
      calls.push(req.postDataJSON());
      return route.fulfill({
        contentType: "application/x-ndjson",
        body:
          JSON.stringify({ type: "text", text: "एक उदाहरण" }) +
          "\n" +
          JSON.stringify({
            type: "action",
            kind: "draft",
            topic: proposal,
            language: "hi-IN",
          }) +
          '\n{"type":"done"}\n',
      });
    }
    const pathname = new URL(req.url()).pathname;
    if (pathname === "/v1/coach")
      return route.fulfill({
        json: { enabled: true, canCreate: true, history: [] },
      });
    if (pathname === "/v1/documents") return route.fulfill({ json: [] });
    if (pathname === "/v1/briefing")
      return route.fulfill({ json: { enabled: false } });
    return route.fulfill({ json: { items: [], cursor: null } });
  };
  await page.route(match, intercept);
  try {
    const button = (name) => page.getByRole("button", { name, exact: true });
    const ask = page.getByLabel("Ask your learning coach", { exact: true });
    const start = button("Start voice input");
    const reads = recordings.length;
    const tracks = () => page.evaluate(() => window.tracks.length);
    const before = await tracks();
    await button("My learning").click();
    await ask.fill("समझाइए");
    assert.equal(await tracks(), before);
    await page.evaluate(() => (window.denyMic = true));
    await start.click();
    await page
      .getByRole("alert")
      .filter({ hasText: /Allow microphone access/ })
      .waitFor();
    assert.equal(await ask.inputValue(), "समझाइए");
    await page.evaluate(() => (window.denyMic = false));
    await start.click();
    await page.getByText("Listening in Hindi").waitFor();
    assert(await ask.isDisabled());
    assert.equal(await button("Send to coach").count(), 0);
    await button("Cancel voice input").click();
    assert.equal(await ask.inputValue(), "समझाइए");
    assert.equal(recordings.length, reads);
    await start.click();
    await page.getByText(/0:0[1-9] \/ 0:25/).waitFor();
    await button("Stop and transcribe").click();
    await page.getByText("Review your transcript before sending.").waitFor();
    assert.equal(recordings.length, reads + 1);
    assert.equal(recordings.at(-1).headers()["x-chalk-language"], "hi-IN");
    assert.equal(await ask.inputValue(), "समझाइए " + transcript);
    assert.equal(calls.length, 0);
    assert(
      await page.evaluate(() =>
        window.tracks.every((t) => t.readyState === "ended"),
      ),
    );
    const edited = "बादल कैसे बनते हैं?";
    await ask.fill(edited);
    await button("Send to coach").click();
    await page.getByText("एक उदाहरण", { exact: true }).waitFor();
    assert.equal(calls.length, 1);
    assert.equal(calls[0].message, edited);
    page.once("dialog", (d) => d.accept());
    await button("Edit lesson draft").click();
    const draft = page.locator("textarea");
    await draft.waitFor();
    assert.equal(await draft.inputValue(), proposal);
    await button("New chat").click();
    console.log(
      "Chrome coach Hindi voice, cancellation and editable draft passed.",
    );
  } finally {
    await page.unroute(match, intercept);
  }
}
