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

const findUsage = (ctx: QueryCtx, owner: string, key: string) =>
  ctx.db
    .query("coachUsage")
    .withIndex("by_key", (q) => q.eq("owner", owner).eq("key", key))
    .unique();

export const read = internalQuery({
  args: { owner: v.string() },
  handler: async (ctx, { owner }) => {
    const row = await find(ctx, owner);
    return {
      history: row?.history ?? [],
      session: row?.session ?? null,
      epoch: row?.epoch ?? 0,
      pendingCleanup: !!row?.temporary,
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
    const previous = await findUsage(ctx, owner, key);
    if (previous || (row?.busyUntil && row.busyUntil > now))
      throw new ConvexError(409);
    // A worker can disappear after submitting a turn. Preserve the old
    // request key so recovery never replays an uncertain paid request.
    if (row?.key) {
      const prior = await findUsage(ctx, owner, row.key);
      if (prior?.state === "pending")
        await ctx.db.patch(prior._id, { state: "interrupted" });
    }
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
    return {
      session: row?.session ?? null,
      epoch: row?.epoch ?? 0,
      temporary: row?.temporary ?? null,
    };
  },
});

export const bind = internalMutation({
  args: {
    owner: v.string(),
    key: v.string(),
    session: v.string(),
    temporary: v.optional(v.boolean()),
  },
  handler: async (ctx, { owner, key, session, temporary }) => {
    const row = await find(ctx, owner);
    if (!row || row.key !== key) throw new ConvexError(409);
    if (temporary) {
      if (!session) throw new ConvexError(400);
      await ctx.db.patch(row._id, { temporary: session });
    } else {
      if (row.session && row.session !== session) throw new ConvexError(409);
      await ctx.db.patch(row._id, { session });
    }
  },
});

export const finish = internalMutation({
  args: {
    owner: v.string(),
    key: v.string(),
    success: v.boolean(),
    cleaned: v.optional(v.boolean()),
    message: v.optional(v.string()),
    reply: v.optional(v.string()),
    input: v.optional(v.number()),
    output: v.optional(v.number()),
  },
  handler: async (
    ctx,
    { owner, key, success, cleaned, message, reply, input, output },
  ) => {
    const row = await find(ctx, owner);
    const usage = await findUsage(ctx, owner, key);
    if (!usage || !row || row.key !== key) throw new ConvexError(409);
    const release = {
      key: undefined,
      busyUntil: undefined,
      ...(cleaned ? { temporary: undefined } : {}),
    };
    if (usage.reset && success) {
      await ctx.db.patch(row._id, {
        ...release,
        epoch: row.epoch + 1,
        history: [],
        session: undefined,
        temporary: undefined,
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
