/** Private coach context. Recompute evidence instead of persisting a second learning history. */
import { ConvexError, v } from "convex/values";
import type { Doc, Id } from "./_generated/dataModel";
import { internalMutation, internalQuery, type QueryCtx } from "./_generated/server";

const ownerArg = { owner: v.string() };

function findGoal(ctx: QueryCtx, owner: string) {
  if (!owner.trim()) throw new ConvexError(400);
  return ctx.db.query("learningGoals").withIndex("by_owner", (q) => q.eq("owner", owner)).unique();
}

function validDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(value);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

export const saveLearningGoal = internalMutation({
  args: {
    ...ownerArg,
    goal: v.string(),
    dailyMinutes: v.number(),
    deadline: v.optional(v.string()),
    timezone: v.optional(v.string()),
  },
  handler: async (ctx, { owner, ...profile }) => {
    profile.goal = profile.goal.trim();
    const { goal, dailyMinutes, deadline, timezone } = profile;
    if (
      !goal || [...goal].length > 350 ||
      !Number.isInteger(dailyMinutes) || dailyMinutes < 1 || dailyMinutes > 1440 ||
      (deadline !== undefined && !validDate(deadline)) ||
      (timezone !== undefined && (timezone.length > 80 || !/^[a-zA-Z0-9_+-]+(?:\/[a-zA-Z0-9_+-]+)*$/.test(timezone)))
    ) throw new ConvexError(400);
    const current = await findGoal(ctx, owner);
    // Replace the complete profile so clearing an optional deadline actually removes it.
    if (current) await ctx.db.replace("learningGoals", current._id, { owner, ...profile });
    else await ctx.db.insert("learningGoals", { owner, ...profile });
    return profile;
  },
});

export const forgetLearning = internalMutation({
  args: ownerArg,
  handler: async (ctx, { owner }) => {
    const current = await findGoal(ctx, owner);
    if (current) await ctx.db.delete("learningGoals", current._id);
    return { deleted: true };
  },
});

type Chapter = Doc<"paths">["chapters"][number];
function outcome(check: Chapter["diagnostic"], closed = false) {
  if (!check) return null;
  if (check.choice === undefined) return closed ? "skipped" : "pending";
  return check.choice === -1 ? "skipped" : check.choice === check.answer;
}

function evidence(card: Doc<"revisionCards">) {
  const { _id, job, scene, atMs, kind, ref, attempts, known, due, updatedAt, recent } = card;
  const lastResult = recent.findLast((event) => !event.review)?.grade ?? null;
  const selfReview = recent.findLast((event) => event.review)?.grade ?? null;
  // A positive self-rating never proves understanding. Open-ended PDF practice may
  // also be self-rated. An older outcome outside the retained history is unknown.
  const status =
    lastResult === "again" || recent.at(-1)?.grade === "again" ? "needs_practice" :
    lastResult === "known" && kind !== "practice" ? "demonstrated" : "unassessed";
  return {
    id: _id, job, scene, atMs, kind, ref, attempts, known, due, updatedAt,
    lastResult, selfReview, status,
  };
}

function lesson(row: Doc<"jobs">) {
  return {
    id: row._id,
    title: row.title || "Saved lesson",
    language: row.details?.language ?? "en-IN",
    seconds: Math.ceil(row.segments.reduce((total, segment) => total + segment, 0)),
  };
}

export const learningSnapshot = internalQuery({
  args: ownerArg,
  handler: async (ctx, { owner }) => {
    const [goal, paths, library, due, recent] = await Promise.all([
      findGoal(ctx, owner),
      ctx.db.query("paths").withIndex("by_owner", (q) => q.eq("owner", owner)).order("desc").take(24),
      ctx.db.query("jobs").withIndex("by_owner_status", (q) =>
        q.eq("owner", owner).eq("status", "complete")).order("desc").take(24),
      ctx.db.query("revisionCards").withIndex("by_owner_due", (q) => q.eq("owner", owner)).take(32),
      ctx.db.query("revisionCards").withIndex("by_owner", (q) => q.eq("owner", owner)).order("desc").take(16),
    ]);
    const ready = paths.filter((path) => path.status === "ready").slice(0, 8);
    const cards = [...new Map([...due, ...recent].map((card) => [card._id, card])).values()];
    // A valid bookmark can point to a lesson older than the recent library.
    const lessons = new Map(library.map((row) => [row._id, lesson(row)]));
    const needed = new Set<Id<"jobs">>(cards.map((card) => card.job));
    for (const path of ready) {
      for (const c of path.chapters) if (c.jobId) needed.add(c.jobId);
    }
    for (const id of needed) {
      if (lessons.has(id)) continue;
      const row = await ctx.db.get("jobs", id);
      if (row?.owner === owner && row.status === "complete") lessons.set(id, lesson(row));
    }
    const concepts = [];
    for (const card of cards) {
      if (!lessons.has(card.job)) continue;
      if (card.document && (await ctx.db.get("documents", card.document))?.owner !== owner) continue;
      concepts.push(evidence(card));
    }
    const profile = goal && {
      goal: goal.goal,
      dailyMinutes: goal.dailyMinutes,
      deadline: goal.deadline,
      timezone: goal.timezone,
    };
    return {
      profile,
      paths: ready.map((path) => ({
        id: path._id,
        title: path.title ?? path.goal,
        goal: path.goal,
        level: path.level,
        language: path.language,
        chapters: path.chapters.map((part, index) => {
          const linked = part.jobId && lessons.get(part.jobId);
          return {
            index, title: part.title, objective: part.objective, completed: part.completed,
            jobId: linked?.id ?? null,
            seconds: linked?.seconds,
            diagnostic: outcome(part.diagnostic, part.practice?.choice !== undefined),
            practice: outcome(part.practice),
          };
        }),
      })),
      lessons: [...lessons.values()],
      concepts,
    };
  },
});
