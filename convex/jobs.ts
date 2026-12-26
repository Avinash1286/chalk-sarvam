import { ConvexError, v } from "convex/values";
import { internal } from "./_generated/api";
import type { Doc, Id } from "./_generated/dataModel";
import { internalMutation, internalQuery } from "./_generated/server";
import type { MutationCtx, QueryCtx } from "./_generated/server";
import { failure, fileRef, kind } from "./schema";
import { findFile, publish, readFile } from "./storage";

const LEASE_MS = 45_000;
const EPSILON = 0.05;
const SOURCE = -2;
const FINAL = -1;
const ownerArgs = { id: v.string(), owner: v.string() };
const leaseArgs = { id: v.string(), lease: v.string() };
const released = { lease: undefined, worker: undefined, expires: undefined };
const duration = (job: Doc<"jobs">) => job.segments.reduce((a, b) => a + b, 0);
const positive = (n: number) => Number.isFinite(n) && n > 0;

async function owned(ctx: QueryCtx, args: { id: string; owner: string }) {
  const id = ctx.db.normalizeId("jobs", args.id);
  const job = id && (await ctx.db.get("jobs", id));
  if (!job || job.owner !== args.owner) throw new ConvexError(404);
  return job;
}

async function active(ctx: QueryCtx, args: { id: string; lease: string }) {
  const id = ctx.db.normalizeId("jobs", args.id);
  const job = id && (await ctx.db.get("jobs", id));
  if (
    !job ||
    job.status !== "running" ||
    job.lease !== args.lease ||
    (job.expires ?? 0) <= Date.now()
  ) {
    throw new ConvexError(409);
  }
  return job;
}

async function enqueue(ctx: MutationCtx, id: Id<"jobs">, due: number) {
  await ctx.db.patch("jobs", id, {
    ...released,
    status: "queued",
    ready: false,
    due,
    updatedAt: Date.now(),
  });
  await ctx.scheduler.runAt(due, internal.jobs.wake, { id });
}

export const wake = internalMutation({
  args: { id: v.id("jobs") },
  handler: async (ctx, { id }): Promise<void> => {
    const job = await ctx.db.get("jobs", id);
    if (job?.status === "queued" && !job.ready && (job.due ?? 0) <= Date.now()) {
      await ctx.db.patch("jobs", id, { ready: true, due: undefined });
    }
  },
});

export const create = internalMutation({
  args: { owner: v.string(), key: v.string(), source: fileRef, kind },
  handler: async (ctx, { owner, key, source, kind }) => {
    if (!owner.trim() || !key.trim()) throw new ConvexError(400);
    const row = await ctx.db
      .query("jobs")
      .withIndex("by_owner_key", (q) => q.eq("owner", owner).eq("key", key))
      .unique();
    if (row) {
      const prior = await findFile(ctx, row._id, SOURCE);
      if (kind !== row.kind || !prior) throw new ConvexError(409);
      await publish(ctx, row._id, SOURCE, source, prior);
      return { id: row._id, status: row.status };
    }
    const now = Date.now();
    const id = await ctx.db.insert("jobs", {
      owner,
      key,
      kind,
      status: "queued",
      ready: false,
      createdAt: now,
      updatedAt: now,
      attempt: 0,
      segments: [],
    });
    await publish(ctx, id, SOURCE, source);
    await enqueue(ctx, id, now);
    return { id, status: "queued" };
  },
});

export const status = internalQuery({
  args: ownerArgs,
  handler: async (ctx, args) => {
    const job = await owned(ctx, args);
    return {
      id: job._id,
      status: job.status,
      segments: job.segments,
      totalSeconds: job.totalSeconds ?? null,
      error: job.error ?? null,
      createdAt: job.createdAt,
      updatedAt: job.updatedAt,
      attempt: job.attempt,
    };
  },
});

export const file = internalQuery({
  args: { ...ownerArgs, index: v.number() },
  handler: async (ctx, args) => {
    const job = await owned(ctx, args);
    if (
      job.status === "cancelled" ||
      !Number.isSafeInteger(args.index) ||
      args.index < FINAL ||
      args.index >= job.segments.length ||
      (args.index === FINAL && job.status !== "complete")
    ) {
      throw new ConvexError(404);
    }
    return readFile(ctx, job._id, args.index);
  },
});

export const cancel = internalMutation({
  args: ownerArgs,
  handler: async (ctx, args) => {
    const job = await owned(ctx, args);
    if (job.status !== "cancelled") {
      await ctx.db.patch("jobs", job._id, {
        ...released,
        status: "cancelled",
        ready: false,
        due: undefined,
        error: undefined,
        updatedAt: Date.now(),
      });
    }
    return { status: "cancelled" };
  },
});

export const claim = internalMutation({
  args: { worker: v.string(), lease: v.string() },
  handler: async (ctx, { worker, lease }) => {
    if (!worker.trim()) throw new ConvexError(400);
    const job = await ctx.db
      .query("jobs")
      .withIndex("by_ready", (q) => q.eq("ready", true))
      .first();
    if (!job) return null;
    const id = job._id;
    const attempt = job.attempt + 1;
    const expires = Date.now() + LEASE_MS;
    const source = await readFile(ctx, id, SOURCE);
    await ctx.db.patch("jobs", id, {
      status: "running",
      ready: false,
      attempt,
      worker,
      lease,
      expires,
      updatedAt: Date.now(),
    });
    await ctx.scheduler.runAt(expires, internal.jobs.watch, { id, attempt });
    return { id, attempt, lease, kind: job.kind, source, segments: job.segments };
  },
});

export const heartbeat = internalMutation({
  args: leaseArgs,
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    await ctx.db.patch("jobs", job._id, { expires: Date.now() + LEASE_MS, updatedAt: Date.now() });
    return { ok: true };
  },
});

export const start = internalMutation({
  args: { ...leaseArgs, totalSeconds: v.number() },
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    if (!positive(args.totalSeconds)) throw new ConvexError(400);
    if (job.totalSeconds !== undefined && job.totalSeconds !== args.totalSeconds) {
      throw new ConvexError(409);
    }
    await ctx.db.patch("jobs", job._id, { totalSeconds: args.totalSeconds, updatedAt: Date.now() });
    return { ok: true };
  },
});

export const segment = internalMutation({
  args: { ...leaseArgs, index: v.number(), duration: v.number(), file: fileRef },
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    const index = args.index;
    if (!positive(args.duration) || !Number.isSafeInteger(index) || index < 0)
      throw new ConvexError(400);
    if (job.totalSeconds === undefined || index > job.segments.length) throw new ConvexError(409);
    if (index < job.segments.length) {
      const prior = await findFile(ctx, job._id, index);
      if (!prior || job.segments[index] !== args.duration) throw new ConvexError(409);
      await publish(ctx, job._id, index, args.file, prior);
    } else {
      if (duration(job) + args.duration > job.totalSeconds + EPSILON) throw new ConvexError(409);
      await publish(ctx, job._id, index, args.file);
      await ctx.db.patch("jobs", job._id, {
        segments: [...job.segments, args.duration],
        updatedAt: Date.now(),
      });
    }
    return { ok: true };
  },
});

export const finish = internalMutation({
  args: { ...leaseArgs, file: fileRef },
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    if (
      !job.segments.length ||
      job.totalSeconds === undefined ||
      Math.abs(duration(job) - job.totalSeconds) > EPSILON
    )
      throw new ConvexError(409);
    await publish(ctx, job._id, FINAL, args.file);
    await ctx.db.patch("jobs", job._id, { ...released, status: "complete", updatedAt: Date.now() });
    return { ok: true };
  },
});

export const fail = internalMutation({
  args: { ...leaseArgs, error: failure },
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    await ctx.db.patch("jobs", job._id, {
      ...released,
      status: "failed",
      error: args.error,
      updatedAt: Date.now(),
    });
    return { ok: true };
  },
});

async function expire(ctx: MutationCtx, job: Doc<"jobs">) {
  // A generation lease may have paid for a prediction that never reached us.
  if (job.kind === "render" && job.attempt < 3) {
    await enqueue(ctx, job._id, Date.now() + job.attempt * 1000);
  } else {
    await ctx.db.patch("jobs", job._id, {
      ...released,
      status: "failed",
      updatedAt: Date.now(),
      error: job.kind === "render" ? "render_failed" : "generation_failed",
    });
  }
}

export const watch = internalMutation({
  args: { id: v.id("jobs"), attempt: v.number() },
  handler: async (ctx, args): Promise<void> => {
    const job = await ctx.db.get("jobs", args.id);
    if (!job || job.status !== "running" || job.attempt !== args.attempt) return;
    if (job.expires !== undefined && job.expires > Date.now()) {
      // Heartbeats move the deadline. Keep only one scheduled watcher per attempt.
      await ctx.scheduler.runAt(job.expires, internal.jobs.watch, args);
    } else {
      await expire(ctx, job);
    }
  },
});

export const recover = internalMutation({
  args: {},
  handler: async (ctx): Promise<void> => {
    const now = Date.now();
    const expired = await ctx.db
      .query("jobs")
      .withIndex("by_expiry", (q) => q.eq("status", "running").lte("expires", now))
      .take(32);
    const due = await ctx.db
      .query("jobs")
      .withIndex("by_due", (q) => q.eq("status", "queued").eq("ready", false).lte("due", now))
      .take(32);
    for (const job of expired) await expire(ctx, job);
    for (const job of due) await ctx.db.patch("jobs", job._id, { ready: true, due: undefined });
  },
});
