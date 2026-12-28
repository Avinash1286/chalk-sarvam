/** Owner-only recall. Retain the source pointer and outcome, never a learner's answer. */
import { ConvexError, v } from "convex/values";
import type { Doc, Id } from "./_generated/dataModel";
import {
  internalMutation,
  internalQuery,
  type MutationCtx,
  type QueryCtx,
} from "./_generated/server";
import { ownedDocument } from "./documents";
import { owned, sceneAt, sceneCuts } from "./jobs";
import { activity, grade } from "./schema";

type Card = Doc<"revisionCards">;
type Grade = Card["recent"][number]["grade"];
const intervals = [1, 3, 7, 14, 30, 60];
const ownerArgs = { owner: v.string(), id: v.string() };

function project(card: Card) {
  const { _id, _creationTime, owner, document, recent, ...progress } = card;
  return { id: _id, ...progress, recent: recent.map(({ key, ...event }) => event) };
}

async function available(ctx: QueryCtx, card: Card, owner: string) {
  if (card.owner !== owner) return false;
  const job = await ctx.db.get("jobs", card.job);
  if (!job || job.owner !== owner || job.status === "cancelled") return false;
  return !card.document || (await ctx.db.get("documents", card.document))?.owner === owner;
}

async function getCard(ctx: QueryCtx, args: { id: string; owner: string }) {
  const id = ctx.db.normalizeId("revisionCards", args.id);
  const card = id && (await ctx.db.get("revisionCards", id));
  if (!card || !(await available(ctx, card, args.owner))) throw new ConvexError(404);
  return card;
}

export const list = internalQuery({
  args: { owner: v.string(), cursor: v.union(v.string(), v.null()) },
  handler: async (ctx, { owner, cursor }) => {
    const batch = await ctx.db
      .query("revisionCards")
      .withIndex("by_owner", (q) => q.eq("owner", owner))
      .paginate({ cursor, numItems: 48 });
    // A source can be deleted while a scheduled cleanup batch is pending.
    const items = [];
    for (const card of batch.page) if (await available(ctx, card, owner)) items.push(project(card));
    return { items, cursor: batch.isDone ? null : batch.continueCursor, now: Date.now() };
  },
});

function graded(
  card: Pick<Card, "attempts" | "known" | "due" | "recent" | "step">,
  result: Grade,
  key: string,
  review: boolean,
) {
  if (!/^[a-f0-9]{64}$/.test(key)) throw new ConvexError(400);
  const now = Date.now();
  // A retry in the same sitting counts as practice but cannot fast-forward the schedule.
  let { due, step } = card;
  if (result === "again") {
    step = 0;
    due = now + 10 * 60_000;
  } else if (now >= due) {
    step = Math.min(intervals.length, step + 1);
    due = now + intervals[step - 1] * 86_400_000;
  }
  return {
    due,
    step,
    attempts: card.attempts + 1,
    known: card.known + Number(result === "known"),
    updatedAt: now,
    recent: [...card.recent.slice(-7), { time: now, grade: result, key, review }],
  };
}

async function upsert(
  ctx: MutationCtx,
  job: Doc<"jobs">,
  atMs: number,
  kind: Card["kind"],
  key: string,
  result?: Grade,
  concept?: string,
) {
  const { scene } = sceneAt(job, atMs);
  let document: Id<"documents"> | undefined;
  if (kind === "practice") {
    const id = job.details?.study?.document;
    if (!id || !concept || !job.sourceIds?.[scene - 1]?.includes(concept))
      throw new ConvexError(400);
    document = (await ownedDocument(ctx, { id, owner: job.owner }))._id;
  } else if (concept !== undefined) throw new ConvexError(400);

  const ref = concept ?? String(kind === "doubt" ? atMs : scene);
  const card = await ctx.db
    .query("revisionCards")
    .withIndex("by_source", (q) => q.eq("job", job._id).eq("kind", kind).eq("ref", ref))
    .unique();
  if (card) {
    if (!result || card.recent.some((x) => x.key === key)) return;
    await ctx.db.patch("revisionCards", card._id, { atMs, ...graded(card, result, key, false) });
  } else {
    const initial = {
      attempts: 0,
      known: 0,
      recent: [],
      step: 0,
      due: Date.now(),
      updatedAt: Date.now(),
    };
    await ctx.db.insert("revisionCards", {
      job: job._id,
      owner: job.owner,
      kind,
      ref,
      document,
      scene,
      atMs,
      ...(result ? graded(initial, result, key, false) : initial),
    });
  }
}

export const record = internalMutation({
  args: {
    ...ownerArgs,
    kind: activity,
    key: v.string(),
    atMs: v.optional(v.number()),
    result: v.optional(grade),
    concept: v.optional(v.string()),
  },
  handler: async (ctx, args) => {
    const job = await owned(ctx, args);
    if (job.status === "cancelled") throw new ConvexError(404);
    const { kind, key, atMs, result, concept } = args;
    if (kind === "scene") {
      if (job.status !== "complete") throw new ConvexError(409);
      if (atMs !== undefined || result || concept !== undefined) throw new ConvexError(400);
      const end = Math.round(job.segments.reduce((a, b) => a + b, 0) * 1000);
      // Use the last frame of each scene so the recall card covers the entire explanation.
      for (const cut of [...sceneCuts(job), end])
        await upsert(ctx, job, Math.min(end, cut) - 1, kind, key);
    } else {
      if (atMs === undefined || (kind === "doubt") !== (result === undefined))
        throw new ConvexError(400);
      await upsert(ctx, job, atMs, kind, key, result, concept);
    }
    return { saved: true };
  },
});

export const review = internalMutation({
  args: { ...ownerArgs, key: v.string(), attempts: v.number(), result: grade },
  handler: async (ctx, args) => {
    const card = await getCard(ctx, args);
    if (card.recent.some((x) => x.key === args.key)) return project(card);
    if (card.attempts !== args.attempts) throw new ConvexError(409);
    const change = graded(card, args.result, args.key, true);
    await ctx.db.patch("revisionCards", card._id, change);
    return project({ ...card, ...change });
  },
});

export const forget = internalMutation({
  args: ownerArgs,
  handler: async (ctx, args) => {
    const card = await getCard(ctx, args);
    await ctx.db.delete("revisionCards", card._id);
    return { deleted: true };
  },
});
