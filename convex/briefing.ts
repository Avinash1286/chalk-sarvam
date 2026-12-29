/** One opted-in daily review per learner. No model calls, notifications or generated media. */
import { ConvexError, v } from "convex/values";
import { internal } from "./_generated/api";
import type { Doc } from "./_generated/dataModel";
import {
  internalMutation,
  internalQuery,
  type MutationCtx,
  type QueryCtx,
} from "./_generated/server";
import { sceneCuts } from "./jobs";

type Schedule = Doc<"dailyBriefings">;
const ownerArg = { owner: v.string() };
const off = { enabled: false };
const hour = 3_600_000;

function find(ctx: QueryCtx, owner: string) {
  return ctx.db
    .query("dailyBriefings")
    .withIndex("by_owner", (q) => q.eq("owner", owner))
    .unique();
}

async function view(ctx: QueryCtx, row: Schedule | null) {
  if (!row || row.slots.at(-1)! <= Date.now()) return off;
  const { minute, timezone, slots, preparedAt } = row;
  const items = [];
  // A lesson can be deleted or regraded between the morning schedule and opening Studio.
  for (const id of row.cards) {
    const card = await ctx.db.get("revisionCards", id);
    if (!card || card.owner !== row.owner || card.due > (preparedAt ?? 0))
      continue;
    const job = await ctx.db.get("jobs", card.job);
    if (job?.owner !== row.owner || job.status !== "complete") continue;
    if (
      card.document &&
      (await ctx.db.get("documents", card.document))?.owner !== row.owner
    )
      continue;
    const atMs =
      card.kind === "scene" ? (sceneCuts(job)[card.scene - 2] ?? 0) : card.atMs;
    items.push({
      job: job._id,
      title: job.title || "Saved lesson",
      kind: card.kind,
      scene: card.scene,
      atMs,
      weak: card.attempts > 0 && card.step === 0,
    });
    if (items.length === 3) break;
  }
  return {
    enabled: true,
    minute,
    timezone,
    next: slots[0],
    until: slots.at(-1),
    preparedAt: preparedAt ?? null,
    items,
  };
}

export const read = internalQuery({
  args: ownerArg,
  handler: async (ctx, { owner }) => view(ctx, await find(ctx, owner)),
});

async function stop(ctx: MutationCtx, row: Schedule) {
  const job = await ctx.db.system.get("_scheduled_functions", row.scheduled);
  if (job?.state.kind === "pending") await ctx.scheduler.cancel(row.scheduled);
  await ctx.db.delete("dailyBriefings", row._id);
}

export const pause = internalMutation({
  args: ownerArg,
  handler: async (ctx, { owner }) => {
    const row = await find(ctx, owner);
    if (row) await stop(ctx, row);
    return off;
  },
});

// Drop missed dates on a delayed wake. The final slot expires the schedule after 30 days.
async function plan(ctx: MutationCtx, owner: string, slots: number[]) {
  const now = Date.now();
  const remaining = slots.filter((t) => t > now);
  if (!remaining.length) return null;
  const next = remaining[0];
  const scheduled: Schedule["scheduled"] = await ctx.scheduler.runAt(
    next,
    internal.briefing.wake,
    { owner, next },
  );
  const ready = remaining.length < slots.length;
  const due = ready
    ? await ctx.db
        .query("revisionCards")
        .withIndex("by_owner_due", (q) => q.eq("owner", owner).lte("due", now))
        .take(32)
    : [];
  const weak = (c: Doc<"revisionCards">) =>
    Number(c.attempts > 0 && c.step === 0);
  return {
    slots: remaining,
    scheduled,
    preparedAt: ready ? now : undefined,
    cards: due.sort((a, b) => weak(b) - weak(a)).map((c) => c._id),
  };
}

export const wake = internalMutation({
  args: { ...ownerArg, next: v.number() },
  handler: async (ctx, { owner, next }): Promise<void> => {
    const row = await find(ctx, owner);
    if (!row || row.slots[0] !== next || next > Date.now()) return;
    const update = await plan(ctx, owner, row.slots);
    if (update) await ctx.db.patch("dailyBriefings", row._id, update);
    else await ctx.db.delete("dailyBriefings", row._id);
  },
});

export const enable = internalMutation({
  args: {
    ...ownerArg,
    minute: v.number(),
    timezone: v.string(),
    slots: v.array(v.number()),
  },
  handler: async (ctx, { owner, minute, timezone, slots }) => {
    // Local calendar instants from the browser handle daylight-saving changes and fractional offsets.
    if (
      !owner ||
      !Number.isInteger(minute) ||
      minute < 0 ||
      minute >= 1440 ||
      timezone.length > 80 ||
      !/^[-A-Za-z0-9_+]+(?:\/[-A-Za-z0-9_+]+)*$/.test(timezone) ||
      slots.length !== 31 ||
      Math.abs(slots[0] - Date.now()) > 26 * hour ||
      slots.some(
        (t, i) =>
          !Number.isSafeInteger(t) ||
          (i > 0 && Math.abs(t - slots[i - 1] - 24 * hour) > 2 * hour),
      )
    )
      throw new ConvexError(400);
    const previous = await find(ctx, owner);
    if (previous) {
      if (
        previous.minute === minute &&
        previous.timezone === timezone &&
        previous.slots.at(-1) === slots.at(-1)
      )
        return view(ctx, previous);
      await stop(ctx, previous);
    }
    const schedule = await plan(ctx, owner, slots);
    if (!schedule) throw new ConvexError(400);
    const id = await ctx.db.insert("dailyBriefings", {
      owner,
      minute,
      timezone,
      ...schedule,
    });
    return view(ctx, await ctx.db.get("dailyBriefings", id));
  },
});
