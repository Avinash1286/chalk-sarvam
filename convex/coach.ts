import { ConvexError, v } from "convex/values";
import {
  internalMutation,
  internalQuery,
  type QueryCtx,
} from "./_generated/server";

const find = (ctx: QueryCtx, owner: string) =>
  ctx.db
    .query("coachSessions")
    .withIndex("by_owner", (q) => q.eq("owner", owner))
    .unique();

export const read = internalQuery({
  args: { owner: v.string() },
  handler: async (ctx, { owner }) => {
    const row = await find(ctx, owner);
    return {
      history: row?.history ?? [],
      session: row?.session ?? null,
      epoch: row?.epoch ?? 0,
    };
  },
});

export const begin = internalMutation({
  args: {
    owner: v.string(),
    key: v.string(),
    digest: v.string(),
    reset: v.boolean(),
  },
  handler: async (ctx, { owner, key, digest, reset }) => {
    const row = await find(ctx, owner);
    const now = Date.now();
    const previous = await ctx.db
      .query("coachUsage")
      .withIndex("by_key", (q) => q.eq("owner", owner).eq("key", key))
      .unique();
    if (previous || (row?.busyUntil && row.busyUntil > now))
      throw new ConvexError(409);
    const lock = { busyUntil: now + 150_000, key };
    if (row) await ctx.db.patch(row._id, lock);
    else
      await ctx.db.insert("coachSessions", {
        owner,
        ...lock,
        epoch: 0,
        history: [],
      });
    await ctx.db.insert("coachUsage", {
      owner,
      key,
      digest,
      reset,
      state: "pending",
      at: now,
    });
    return { session: row?.session ?? null, epoch: row?.epoch ?? 0 };
  },
});

export const bind = internalMutation({
  args: { owner: v.string(), key: v.string(), session: v.string() },
  handler: async (ctx, { owner, key, session }) => {
    const row = await find(ctx, owner);
    if (!row || row.key !== key || (row.session && row.session !== session))
      throw new ConvexError(409);
    await ctx.db.patch(row._id, { session });
  },
});

export const finish = internalMutation({
  args: {
    owner: v.string(),
    key: v.string(),
    success: v.boolean(),
    message: v.optional(v.string()),
    reply: v.optional(v.string()),
    input: v.optional(v.number()),
    output: v.optional(v.number()),
  },
  handler: async (
    ctx,
    { owner, key, success, message, reply, input, output },
  ) => {
    const row = await find(ctx, owner);
    const usage = await ctx.db
      .query("coachUsage")
      .withIndex("by_key", (q) => q.eq("owner", owner).eq("key", key))
      .unique();
    if (!usage || !row || row.key !== key) throw new ConvexError(409);
    const release = { key: undefined, busyUntil: undefined };
    if (usage.reset && success) {
      await ctx.db.patch(row._id, {
        ...release,
        epoch: row.epoch + 1,
        history: [],
        session: undefined,
      });
    } else {
      const history =
        success && message && reply
          ? [
              ...row.history,
              { role: "user", text: message },
              { role: "assistant", text: reply },
            ].slice(-16)
          : row.history;
      await ctx.db.patch(row._id, { ...release, history });
    }
    await ctx.db.patch(usage._id, {
      state: success ? "complete" : "interrupted",
      input,
      output,
    });
  },
});
