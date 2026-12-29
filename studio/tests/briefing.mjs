import assert from "node:assert/strict";

// Run before the coach fixture opens My learning. Only intercept the scheduling transport.
export async function briefingFixture(page, button) {
  const path = new URL("/v1/briefing", page.url()).href;
  const writes = [];
  let data = { enabled: false };
  const routeBriefing = async (route) => {
    const req = route.request();
    if (req.method() !== "GET") {
      writes.push(req.method());
      assert.equal(req.headers()["x-chalk-request"], "studio-v1");
      if (req.method() === "PUT") {
        const { slots, minute, timezone } = req.postDataJSON();
        assert.equal(slots.length, 31);
        assert.equal(minute, 15);
        assert.ok(timezone);
        for (let i = 1; i < slots.length; i++)
          assert.ok(
            Math.abs(slots[i] - slots[i - 1] - 86_400_000) <= 7_200_000,
          );
        data = {
          enabled: true,
          minute,
          timezone,
          next: slots[1],
          until: slots.at(-1),
          preparedAt: Date.now(),
          items: [
            {
              job: "lesson",
              atMs: 3520,
              kind: "doubt",
              scene: 2,
              title: "Review this drawing",
              weak: false,
            },
          ],
        };
      } else if (req.method() === "DELETE") data = { enabled: false };
      else throw Error("Unexpected briefing write");
    }
    return route.fulfill({ json: data });
  };
  await page.route(path, routeBriefing);
  return {
    async exercise() {
      await page
        .locator("summary")
        .filter({ hasText: /^Daily review$/ })
        .click();
      const field = page.getByLabel("Daily review time", { exact: true });
      await field.fill("00:15");
      assert.deepEqual(writes, []);
      await button("Enable daily review").click();
      const item = page.getByText("Review this drawing", { exact: true });
      await item.waitFor();
      await button("Pause daily review").click();
      await item.waitFor({ state: "hidden" });
      assert.deepEqual(writes, ["PUT", "DELETE"]);
    },
    async stop() {
      await page.unroute(path, routeBriefing);
    },
  };
}
