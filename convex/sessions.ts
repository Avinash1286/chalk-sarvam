import { ConvexError, v } from "convex/values";
import type { Doc, Id } from "./_generated/dataModel";
import type { QueryCtx } from "./_generated/server";
import { internalMutation, internalQuery } from "./_generated/server";
import { sessionKind } from "./sessionSchema";

const lifetime = {
  studio: 12 * 60 * 60_000,
  login: 5 * 60_000,
  ticket: 60_000,
  viewer: 60 * 60_000,
};

function find(ctx: QueryCtx, digest: string) {
  if (!/^[a-f0-9]{64}$/.test(digest)) throw new ConvexError(400);
  return ctx.db
    .query("sessions")
    .withIndex("by_digest", (q) => q.eq("digest", digest))
    .unique();
}

async function available(ctx: QueryCtx, owner: string, job: Id<"jobs">) {
  const row = await ctx.db.get("jobs", job);
  return row?.owner === owner && row.status !== "cancelled";
}

export const issueSession = internalMutation({
  args: {
    digest: v.string(),
    kind: sessionKind,
    owner: v.optional(v.string()),
    name: v.optional(v.string()),
    job: v.optional(v.id("jobs")),
    previous: v.optional(v.string()),
  },
  handler: async (ctx, { digest, kind, owner, name, job, previous }) => {
    if (await find(ctx, digest)) throw new ConvexError(409);
    let scope: Doc<"sessions">["scope"];
    if (kind === "studio") {
      if (!owner?.trim() || !name?.trim() || job !== undefined) throw new ConvexError(400);
      if (previous !== undefined) {
        if (previous === digest) throw new ConvexError(409);
        const old = await find(ctx, previous);
        if (old?.scope.kind === "studio") await ctx.db.delete("sessions", old._id);
      }
      scope = { kind, owner, name };
    } else {
      if (name !== undefined || previous !== undefined) throw new ConvexError(400);
      if (kind === "login") {
        if (owner !== undefined || job !== undefined) throw new ConvexError(400);
        scope = { kind };
      } else {
        if (!owner?.trim() || !job) throw new ConvexError(400);
        if (!(await available(ctx, owner, job))) throw new ConvexError(404);
        scope = { kind, owner, job };
      }
    }
    await ctx.db.insert("sessions", { digest, scope, expires: Date.now() + lifetime[kind] });
    return true;
  },
});

// The HTTP action supplies the time on every request. A cached query result
// cannot keep a credential alive pending the next cleanup tick.
export const session = internalQuery({
  args: {
    digest: v.string(),
    kind: v.union(v.literal("studio"), v.literal("viewer")),
    now: v.number(),
  },
  handler: async (ctx, { digest, kind, now }) => {
    const row = await find(ctx, digest);
    if (!row || row.scope.kind !== kind || row.expires <= now) return null;
    const scope = row.scope;
    if (scope.kind === "studio") return { owner: scope.owner, name: scope.name };
    if (scope.kind !== "viewer" || !(await available(ctx, scope.owner, scope.job))) return null;
    return { owner: scope.owner, job: scope.job };
  },
});

// The lookup and delete are one transaction even with concurrent gateways.
export const consumeSession = internalMutation({
  args: { digest: v.string(), kind: v.union(v.literal("login"), v.literal("ticket")) },
  handler: async (ctx, { digest, kind }) => {
    const row = await find(ctx, digest);
    if (!row || row.scope.kind !== kind) return null;
    await ctx.db.delete("sessions", row._id);
    if (row.expires <= Date.now()) return null;
    const scope = row.scope;
    if (scope.kind === "login") return { ok: true };
    if (scope.kind !== "ticket" || !(await available(ctx, scope.owner, scope.job))) return null;
    return { owner: scope.owner, job: scope.job };
  },
});

export const revokeSessions = internalMutation({
  args: { digests: v.array(v.string()) },
  handler: async (ctx, { digests }) => {
    if (digests.length > 64) throw new ConvexError(400);
    for (const digest of new Set(digests)) {
      const row = await find(ctx, digest);
      if (row) await ctx.db.delete("sessions", row._id);
    }
    return true;
  },
});

export const expire = internalMutation({
  args: {},
  handler: async (ctx) => {
    const rows = await ctx.db
      .query("sessions")
      .withIndex("by_expiry", (q) => q.lte("expires", Date.now()))
      .take(128);
    for (const row of rows) await ctx.db.delete("sessions", row._id);
  },
});
