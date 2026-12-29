import assert from "node:assert/strict";
import { notesFlow } from "./coachNotes.mjs";
import { briefingFixture } from "./briefing.mjs";

// Run on the isolated Studio account, after reload and before reviewing cards.
// Only the coach transport is intercepted. Login and progress still use Convex.
export async function coachFlow(page, button) {
  const url = new URL("/v1/coach", page.url()).href;
  const prompt = "मुझे एक उदाहरण दीजिए।";
  const parts = ["एक रोटी को ", "दो बराबर हिस्सों में बाँटिए।"];
  const answer = parts.join("");
  const history = [];
  const writes = [];
  let profile = null;
  const routeCoach = async (route) => {
    const request = route.request();
    if (request.url() === url && request.method() === "GET") {
      return route.fulfill({ json: { enabled: true, history, profile } });
    }
    if (request.url() === url + "/goal" && request.method() === "PUT") {
      profile = request.postDataJSON();
      return route.fulfill({ json: profile });
    }
    writes.push(request);
    if (request.url() === url && request.method() === "DELETE") {
      history.length = 0;
      profile = null;
      return route.fulfill({ status: 204 });
    }
    if (request.url() !== url + "/turn" || request.method() !== "POST")
      return route.abort();
    history.push(
      { role: "user", text: prompt },
      { role: "assistant", text: answer },
    );
    const events = [
      { type: "text", text: "Looking up the lesson…" },
      { type: "text", text: parts[0] },
      { type: "replace", text: answer },
    ];
    events.push({
      type: "action",
      kind: "path",
      path: "test-lesson",
      title: "Practice with halves",
    });
    events.push({
      type: "action",
      kind: "plan",
      title: "Sharing a flatbread",
      goal: profile,
      level: "beginner",
      language: "en-IN",
      schedule: {
        pathId: null,
        feasible: false,
        minimumDailyMinutes: 22,
        days: [
          {
            date: "2027-01-01",
            minutes: 2,
            activities: [
              { kind: "practice", title: "Two equal pieces", minutes: 2 },
            ],
          },
        ],
      },
    });
    return route.fulfill({
      contentType: "application/x-ndjson",
      body: [...events, { type: "done" }]
        .map((event) => JSON.stringify(event) + "\n")
        .join(""),
    });
  };
  const pattern = ({ href }) =>
    href === url || href === url + "/turn" || href === url + "/goal";
  const daily = await briefingFixture(page, button);
  await page.route(pattern, routeCoach);
  try {
    await button("My learning").click();
    await daily.exercise();
    const ask = page.getByLabel("Ask your learning coach", { exact: true });
    await button("Set a study goal").click();
    await page.getByLabel("My goal", { exact: true }).fill("Understand halves");
    await page.getByLabel("Minutes per day").fill("18");
    await button("Save goal").click();
    await button("Understand halves · 18 min/day").waitFor();
    assert.equal(profile.dailyMinutes, 18);
    await ask.fill(prompt);
    assert.equal(writes.length, 0);
    await button("Send to coach").click();
    const response = page.getByText(answer, { exact: true });
    await response.waitFor();
    assert.equal(await page.getByText(/Looking up the lesson/).count(), 0);
    await button("Open path · Practice with halves").waitFor();
    await page
      .getByText("Practise · Two equal pieces · 2 min", { exact: true })
      .waitFor();
    assert.equal(await button("Create full path · Uses credits").count(), 0);
    assert.equal(writes.length, 1);
    assert.equal(writes[0].postDataJSON().message, prompt);
    assert.ok(writes[0].headers()["idempotency-key"]);

    await page.reload();
    await button("My learning").click();
    await response.waitFor();
    assert.equal(writes.length, 1, "Reopening must not issue another turn");
    await button("Understand halves · 18 min/day").waitFor();
    page.once("dialog", (dialog) => dialog.dismiss());
    await button("Reset coach").click();
    assert.equal(writes.length, 1);
    assert.ok(await response.isVisible());
    page.once("dialog", (dialog) => dialog.accept());
    await button("Reset coach").click();
    await response.waitFor({ state: "hidden" });
    assert.deepEqual(
      writes.map((r) => r.method()),
      ["POST", "DELETE"],
    );
    for (const request of writes)
      assert.equal(request.headers()["x-chalk-request"], "studio-v1");
    assert.equal(history.length, 0);
    await notesFlow(page, button);
    console.log("Chrome coach reply, history, cancellation and reset passed.");
  } finally {
    await daily.stop();
    await page.unroute(pattern, routeCoach);
  }
}
