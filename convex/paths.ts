import { ConvexError, v } from "convex/values";
import type { Doc } from "./_generated/dataModel";
import { internalMutation, internalQuery, type QueryCtx } from "./_generated/server";
import { canResume } from "./jobState";
import { chapterContent, pathReceipt, pathRequest } from "./schema";

const ownerArgs = { owner: v.string(), id: v.string() };

export async function ownedPath(ctx: QueryCtx, args: { owner: string; id: string }) {
  const id = ctx.db.normalizeId("paths", args.id);
  const path = id && (await ctx.db.get("paths", id));
  if (!path || path.owner !== args.owner) throw new ConvexError(404);
  return path;
}

type Part = Doc<"paths">["chapters"][number];
function visible(check: Part["diagnostic"]) {
  if (!check) return;
  const { question, choices, choice, answer, explanation } = check;
  return choice === undefined
    ? { question, choices }
    : { question, choices, choice, answer, explanation, correct: answer === choice };
}

async function summary(ctx: QueryCtx, row: Doc<"paths">) {
  const { _id, goal, level, language, status, title, chapters, createdAt, updatedAt } = row;
  return {
    id: _id,
    goal,
    level,
    language,
    status,
    title: title ?? null,
    chapters: await Promise.all(
      chapters.map(async ({ diagnostic, practice, jobId, ...part }, index) => {
        const job = jobId && (await ctx.db.get("jobs", jobId));
        const linked =
          job &&
          job.owner === row.owner &&
          job.status !== "cancelled" &&
          job.chapter?.id === _id &&
          job.chapter.index === index;
        return {
          ...part,
          ...(linked
            ? {
                jobId,
                jobStatus: job.status,
                jobError: job.error ?? null,
                ...(canResume(job) && { jobCanResume: true }),
              }
            : { jobId: null }),
          ...(diagnostic && { diagnostic: visible(diagnostic) }),
          ...(practice && { practice: visible(practice) }),
        };
      }),
    ),
    createdAt,
    updatedAt,
  };
}

export function requireChapter(row: Doc<"paths">, index: number) {
  if (row.status !== "ready") throw new ConvexError(409);
  if (!Number.isSafeInteger(index) || !row.chapters[index]) throw new ConvexError(404);
  return row.chapters[index];
}

export const createPath = internalMutation({
  args: { owner: v.string(), key: v.string(), ...pathRequest },
  handler: async (ctx, { owner, key, goal, level, language }) => {
    const length = [...goal.trim()].length;
    if (!owner.trim() || !key.trim() || length < 3 || length > 350) throw new ConvexError(400);
    const prior = await ctx.db
      .query("pathKeys")
      .withIndex("by_owner_key", (q) => q.eq("owner", owner).eq("key", key))
      .unique();
    if (prior) {
      const row = await ctx.db.get("paths", prior.path);
      if (!row || row.goal !== goal || row.level !== level || row.language !== language)
        throw new ConvexError(409);
      return { id: row._id };
    }
    const now = Date.now();
    const id = await ctx.db.insert("paths", {
      owner,
      goal,
      level,
      language,
      status: "queued",
      chapters: [],
      createdAt: now,
      updatedAt: now,
    });
    await ctx.db.insert("pathKeys", { owner, key, path: id });
    return { id };
  },
});

export const paths = internalQuery({
  args: { owner: v.string(), cursor: v.union(v.string(), v.null()) },
  handler: async (ctx, { owner, cursor }) => {
    const result = await ctx.db
      .query("paths")
      .withIndex("by_owner", (q) => q.eq("owner", owner))
      .order("desc")
      .paginate({ numItems: 24, cursor });
    return {
      items: await Promise.all(result.page.map((row) => summary(ctx, row))),
      cursor: result.isDone ? null : result.continueCursor,
    };
  },
});

export const path = internalQuery({
  args: ownerArgs,
  handler: async (ctx, args) => summary(ctx, await ownedPath(ctx, args)),
});

export const saveProgress = internalMutation({
  args: { ...ownerArgs, index: v.number(), completed: v.boolean() },
  handler: async (ctx, args) => {
    const row = await ownedPath(ctx, args);
    const chapter = requireChapter(row, args.index);
    if (chapter.completed === args.completed) return summary(ctx, row);
    chapter.completed = args.completed;
    const update = { chapters: row.chapters, updatedAt: Date.now() };
    await ctx.db.patch("paths", row._id, update);
    return summary(ctx, { ...row, ...update });
  },
});

// Keep the first prediction and transfer attempt even across reloads.
export const answerCheck = internalMutation({
  args: {
    ...ownerArgs,
    index: v.number(),
    kind: v.union(v.literal("practice"), v.literal("diagnostic")),
    choice: v.number(),
  },
  handler: async (ctx, args) => {
    const row = await ownedPath(ctx, args);
    const chapter = requireChapter(row, args.index);
    const check = chapter[args.kind];
    if (!check) throw new ConvexError(404);
    if (!Number.isInteger(args.choice) || args.choice < -1 || args.choice >= check.choices.length)
      throw new ConvexError(400);
    if (check.choice === args.choice) return summary(ctx, row);
    if (
      check.choice !== undefined ||
      (args.kind === "diagnostic" && chapter.practice?.choice !== undefined)
    )
      throw new ConvexError(409);
    check.choice = args.choice;
    const update = { chapters: row.chapters, updatedAt: Date.now() };
    await ctx.db.patch("paths", row._id, update);
    return summary(ctx, { ...row, ...update });
  },
});

export const deletePath = internalMutation({
  args: ownerArgs,
  handler: async (ctx, args) => {
    const row = await ownedPath(ctx, args);
    // A previously requested movie is a separate item in the owner's library.
    await ctx.db.delete("paths", row._id);
  },
});

// A claim is one irreversible admission to a single, bounded Sarvam request.
// An abandoned claim can be failed but can never be dispatched a second time.
export const claimPath = internalMutation({
  args: { lease: v.string() },
  handler: async (ctx, { lease }) => {
    const next = await ctx.db
      .query("paths")
      .withIndex("by_queue", (q) => q.eq("status", "queued"))
      .first();
    if (!next) return null;
    const now = Date.now();
    await ctx.db.patch("paths", next._id, {
      status: "running",
      lease,
      expires: now + 180_000,
      updatedAt: now,
    });
    return { id: next._id, lease, goal: next.goal, level: next.level, language: next.language };
  },
});

const release = { lease: undefined, expires: undefined };
export const finishPath = internalMutation({
  args: {
    id: v.string(),
    lease: v.string(),
    receipt: v.optional(pathReceipt),
    result: v.optional(
      v.object({ title: v.string(), chapters: v.array(v.object(chapterContent)) }),
    ),
  },
  handler: async (ctx, { id, lease, receipt, result }) => {
    const key = ctx.db.normalizeId("paths", id);
    const row = key && (await ctx.db.get("paths", key));
    if (!row || row.status !== "running" || row.lease !== lease || (row.expires ?? 0) <= Date.now())
      throw new ConvexError(409);
    if (
      result &&
      (receipt?.status !== "complete" ||
        !receipt.response_sha256 ||
        !result.title.trim() ||
        result.chapters.length < 3 ||
        result.chapters.length > 6 ||
        result.chapters.some(
          (chapter) =>
            !chapter.title.trim() ||
            !chapter.objective.trim() ||
            !!chapter.diagnostic !== !!chapter.practice ||
            [chapter.diagnostic, chapter.practice].some(
              (q) =>
                q &&
                (![2, 3].includes(q.choices.length) ||
                  new Set(q.choices).size !== q.choices.length ||
                  !Number.isInteger(q.answer) ||
                  q.answer < 0 ||
                  q.answer >= q.choices.length),
            ),
        ))
    )
      throw new ConvexError(400);
    await ctx.db.patch("paths", row._id, {
      ...release,
      receipt,
      status: result ? "ready" : "failed",
      title: result?.title,
      chapters: result?.chapters.map((c) => ({ ...c, jobId: null, completed: false })) ?? [],
      updatedAt: Date.now(),
    });
  },
});

export const expire = internalMutation({
  args: {},
  handler: async (ctx) => {
    const now = Date.now();
    const stale = await ctx.db
      .query("paths")
      .withIndex("by_queue", (q) => q.eq("status", "running").lte("expires", now))
      .take(64);
    for (const row of stale)
      await ctx.db.patch("paths", row._id, { ...release, status: "failed", updatedAt: now });
    return stale.length;
  },
});
