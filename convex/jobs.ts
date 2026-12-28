import { ConvexError, v } from "convex/values";
import { internal } from "./_generated/api";
import type { Doc, Id } from "./_generated/dataModel";
import { internalMutation, internalQuery } from "./_generated/server";
import type { MutationCtx, QueryCtx } from "./_generated/server";
import { ownedDocument } from "./documents";
import { ownedPath, requireChapter } from "./paths";
import { chapterRef, cueMaps, details, failure, fileRef, kind, options, sourceIds } from "./schema";
import { findFile, publish, readFile } from "./storage";

const LEASE_MS = 45_000;
const EPSILON = 0.05;
const SOURCE = -2;
const FINAL = -1;
const POSTER = -3;
const CHECKPOINT = -4;
const ownerArgs = { id: v.string(), owner: v.string() };
const leaseArgs = { id: v.string(), lease: v.string() };
const released = { lease: undefined, worker: undefined, expires: undefined };
const duration = (job: Doc<"jobs">) => job.segments.reduce((a, b) => a + b, 0);
const positive = (n: number) => Number.isFinite(n) && n > 0;

export async function owned(ctx: QueryCtx, args: { id: string; owner: string }) {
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
    error: undefined,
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

// An operator may recover a complete local bundle, but only the owner can
// requeue it. The digest binds this recovery to the original private request.
export const restore = internalMutation({
  args: { id: v.string(), sourceSha256: v.string(), title: v.string(), checkpoint: fileRef },
  handler: async (ctx, { id, sourceSha256, title, checkpoint }) => {
    const jobId = ctx.db.normalizeId("jobs", id);
    const job = jobId && (await ctx.db.get("jobs", jobId));
    if (!job) throw new ConvexError(404);
    if (!title.trim() || [...title].length > 100) throw new ConvexError(400);
    if (
      job.kind !== "generate" ||
      job.status !== "failed" ||
      (job.error !== "generation_failed" && job.error !== "storage_failed") ||
      job.checkpoint ||
      (job.title !== undefined && job.title !== title) ||
      (await findFile(ctx, job._id, SOURCE))?.sha256 !== sourceSha256 ||
      (await findFile(ctx, job._id, CHECKPOINT))
    )
      throw new ConvexError(409);
    await publish(ctx, job._id, CHECKPOINT, checkpoint);
    await ctx.db.patch("jobs", job._id, { checkpoint: true, title, updatedAt: Date.now() });
    return { id: job._id, status: job.status };
  },
});

function canResume(job: Doc<"jobs">) {
  return (
    job.status === "failed" &&
    job.error !== "source_invalid" &&
    (job.kind === "render" || !!job.checkpoint)
  );
}

// Manual retry is safe only when all inputs already exist. Retain the attempt
// counter for scheduled watchdogs and the segment prefix for hash verification.
export const resume = internalMutation({
  args: { ...ownerArgs, key: v.string() },
  handler: async (ctx, { id, owner, key }) => {
    if (!key.trim()) throw new ConvexError(400);
    const job = await owned(ctx, { id, owner });
    if (job.status === "cancelled") throw new ConvexError(409);
    const previous = await ctx.db
      .query("resumes")
      .withIndex("by_owner_key", (q) => q.eq("owner", owner).eq("key", key))
      .unique();
    if (previous) {
      if (previous.job !== job._id) throw new ConvexError(409);
      return { id: job._id, status: job.status };
    }
    if (!canResume(job)) throw new ConvexError(409);
    await ctx.db.insert("resumes", { owner, key, job: job._id });
    await enqueue(ctx, job._id, Date.now());
    return { id: job._id, status: "queued" };
  },
});

const conceptId = /^c[1-9][0-9]*$/;

export const create = internalMutation({
  args: {
    owner: v.string(), key: v.string(), source: fileRef, kind, details: v.optional(details),
    chapter: v.optional(chapterRef),
  },
  handler: async (ctx, { owner, key, source, kind, details, chapter }) => {
    if (!owner.trim() || !key.trim()) throw new ConvexError(400);
    if (details && (!details.topic.trim() || !details.voice.trim())) throw new ConvexError(400);
    const path = chapter && (await ownedPath(ctx, { owner, id: chapter.id }));
    const part = path && chapter && requireChapter(path, chapter.index);
    if (path && (kind !== "generate" || details?.study || path.language !== details?.language))
      throw new ConvexError(400);
    const row = await ctx.db
      .query("jobs")
      .withIndex("by_owner_key", (q) => q.eq("owner", owner).eq("key", key))
      .unique();
    if (row) {
      // A late browser retry must never recreate a deleted paid request.
      if (row.status === "cancelled" || row.chapter?.id !== chapter?.id ||
          row.chapter?.index !== chapter?.index || (part && part.jobId !== row._id))
        throw new ConvexError(409);
      const prior = await findFile(ctx, row._id, SOURCE);
      if (kind !== row.kind || !prior) throw new ConvexError(409);
      await publish(ctx, row._id, SOURCE, source, prior);
      return { id: row._id, status: row.status };
    }
    // Separate tabs can race with *different* keys. Only one may start a paid lesson.
    if (part?.jobId) throw new ConvexError(409);
    if (details?.study) {
      if (kind !== "generate") throw new ConvexError(400);
      const study = details.study;
      const doc = await ownedDocument(ctx, { owner, id: study.document });
      if (doc.status !== "ready") throw new ConvexError(409);
      const { first = 1, last = doc.pages, concepts } = study;
      if (
        !Number.isSafeInteger(first) || !Number.isSafeInteger(last) ||
        first < 1 || last < first || last > doc.pages ||
        concepts.some((id) => !conceptId.test(id)) || new Set(concepts).size !== concepts.length
      ) throw new ConvexError(400);
    }
    const now = Date.now();
    const id = await ctx.db.insert("jobs", {
      owner,
      key,
      kind,
      details,
      chapter,
      status: "queued",
      ready: false,
      createdAt: now,
      updatedAt: now,
      attempt: 0,
      segments: [],
    });
    await publish(ctx, id, SOURCE, source);
    if (path && part) {
      part.jobId = id;
      await ctx.db.patch("paths", path._id, { chapters: path.chapters, updatedAt: now });
    }
    await enqueue(ctx, id, now);
    return { id, status: "queued" };
  },
});

// Expose the same private metadata in both views, never the lease or storage IDs.
function summary(job: Doc<"jobs">) {
  return {
    id: job._id,
    status: job.status,
    kind: job.kind,
    details: job.details ?? null,
    title: job.title ?? null,
    hasPoster: job.hasPoster ?? false,
    canResume: canResume(job),
    assetsReady: job.kind === "render" || !!job.checkpoint,
    sceneEnds: job.sceneEnds ?? [],
    ...(job.details?.study && job.sourceIds ? { sourceIds: job.sourceIds } : {}),
    segments: job.segments,
    totalSeconds: job.totalSeconds ?? null,
    error: job.error ?? null,
    createdAt: job.createdAt,
    updatedAt: job.updatedAt,
    attempt: job.attempt,
  };
}

export const status = internalQuery({
  args: ownerArgs,
  handler: async (ctx, args) => summary(await owned(ctx, args)),
});

// Store an opaque owner-scoped receipt only. Never store the question, dialogue or audio.
export const admitTutor = internalMutation({
  args: { ...ownerArgs, digest: v.string() },
  handler: async (ctx, args) => {
    const job = await owned(ctx, args);
    if (job.status === "cancelled") throw new ConvexError(404);
    if (!job.segments.length || !/^[a-f0-9]{64}$/.test(args.digest)) throw new ConvexError(400);
    const used = await ctx.db.query("tutorRequests")
      .withIndex("by_digest", q => q.eq("digest", args.digest)).unique();
    if (used) throw new ConvexError(409);
    return await ctx.db.insert("tutorRequests", {digest:args.digest, started:Date.now()});
  },
});

export const finishTutor = internalMutation({
  args: { receipt:v.id("tutorRequests"), outcome:v.union(v.literal("complete"),v.literal("interrupted")),
          inputTokens:v.optional(v.number()), outputTokens:v.optional(v.number()) },
  handler: async (ctx,{receipt,...data}) => {
    const row=await ctx.db.get("tutorRequests",receipt);
    if (!row || row.outcome) throw new ConvexError(409);
    await ctx.db.patch("tutorRequests",receipt,data);
  },
});

// A teach-back covers a completed lesson, never a partial or missing transcript.
// Keep words on the original lesson clock so a learner can replay the cited cue.
async function completedLesson(ctx: QueryCtx, job: Doc<"jobs">) {
  if (job.status !== "complete" || !job.sceneEnds?.length) throw new ConvexError(409);
  const files = await ctx.db.query("files")
    .withIndex("by_job_index", q => q.eq("job", job._id).gte("index", 0))
    .take(job.segments.length);
  const scenes = files.flatMap(file => file.cueMaps ?? []);
  if (scenes.length !== job.sceneEnds.length) throw new ConvexError(409);
  const lines = scenes.flatMap(({ scene, cues }, index) => {
    const spoken = cues.map(cue => ({
      scene, atMs: cue.startMs, endMs: cue.endMs, text: cue.words.map(w => w.text).join(" ").trim(),
    })).filter(line => line.text);
    if (scene !== index + 1 || !spoken.length) throw new ConvexError(409);
    return spoken;
  });
  return {
    title: job.title || "Saved lesson",
    language: job.details?.language ?? scenes[0].language,
    lines,
    ...(job.details?.study ? { hasNotes: true } : {}),
  };
}

// Match the renderer's first frame at or after each absolute audio cut (25 fps).
export function sceneCuts(job: Doc<"jobs">) {
  return (job.sceneEnds ?? []).slice(0, -1).map((s) => Math.ceil(s * 25 - 1e-8) * 40);
}

export function sceneAt(job: Doc<"jobs">, atMs: number) {
  if (job.status === "cancelled") throw new ConvexError(404);
  if (!Number.isSafeInteger(atMs) || atMs < 0) throw new ConvexError(400);
  const published = Math.round(duration(job) * 1000);
  if (!published || atMs > published || (atMs === published && job.status !== "complete")) {
    throw new ConvexError(409);
  }
  const previous = sceneCuts(job).filter((ms) => ms <= atMs);
  return { scene: previous.length + 1, start: previous.at(-1) ?? 0, published };
}

export const context = internalQuery({
  args: { ...ownerArgs, atMs: v.number(), teachBack: v.optional(v.literal(true)) },
  handler: async (ctx, args) => {
    const job = await owned(ctx, args);
    const { atMs } = args;
    const { scene, start, published } = sceneAt(job, atMs);
    if (args.teachBack) return completedLesson(ctx, job);
    let end = 0;
    const index = job.segments.findIndex((seconds) => {
      end += seconds;
      return Math.round(end * 1000) > start;
    });
    const file = await ctx.db
      .query("files")
      .withIndex("by_job_index", (q) => q.eq("job", job._id).eq("index", index))
      .unique();
    const map = file?.cueMaps?.find((m) => m.scene === scene && m.startMs === start);
    const spoken = (map?.cues ?? []).filter((c) => c.startMs <= atMs);
    const phrases = spoken.map((c) =>
      c.words.filter((w) => w.atMs <= atMs).map((w) => w.text).join(" "),
    );
    const visible = (map?.regions ?? []).filter((r) => r.atMs <= atMs);
    return {
      atMs,
      title: job.title || "Saved lesson",
      language: job.details?.language ?? map?.language ?? "en-IN",
      scene,
      heading: visible.find((r) => r.title)?.text ?? "",
      phrase: phrases.at(-1) ?? "",
      history: phrases.slice(0, -1),
      ...(job.details?.study ? { hasNotes: true } : {}),
      startMs: spoken.at(-1)?.startMs ?? map?.startMs ?? atMs,
      endMs: Math.min(spoken.at(-1)?.endMs ?? map?.startMs ?? atMs, published),
      regions: visible.map(({ id, kind, text, cue, box }) => ({
        id, kind, box, label: text ?? phrases[cue ?? -1] ?? "",
      })),
    };
  },
});

// A worker may retire local copies only after a terminal generation. Do not
// expose another worker's lease, private lesson details or any file URLs.
export const retention = internalQuery({
  args: { id: v.string() },
  handler: async (ctx, { id }) => {
    const jobId = ctx.db.normalizeId("jobs", id);
    const job = jobId && (await ctx.db.get("jobs", jobId));
    if (!job || job.kind !== "generate" ||
        (job.status !== "complete" && job.status !== "cancelled")) return null;
    return { id: job._id, status: job.status, updatedAt: job.updatedAt };
  },
});

export const library = internalQuery({
  args: { owner: v.string(), cursor: v.union(v.string(), v.null()) },
  handler: async (ctx, { owner, cursor }) => {
    const result = await ctx.db
      .query("jobs")
      .withIndex("by_owner", (q) => q.eq("owner", owner))
      .order("desc")
      .filter((q) => q.neq(q.field("status"), "cancelled"))
      .paginate({ numItems: 24, cursor, maximumRowsRead: 96 });
    return {
      items: result.page.map(summary),
      cursor: result.isDone ? null : result.continueCursor,
    };
  },
});

function findPreferences(ctx: QueryCtx, owner: string) {
  return ctx.db
    .query("preferences")
    .withIndex("by_owner", (q) => q.eq("owner", owner))
    .unique();
}

export const preferences = internalQuery({
  args: { owner: v.string() },
  handler: async (ctx, { owner }) => {
    const row = await findPreferences(ctx, owner);
    if (!row) return null;
    const { revision, seconds, pace, quality, voice, language } = row;
    return { revision, seconds, pace, quality, voice, language };
  },
});

export const savePreferences = internalMutation({
  args: { owner: v.string(), revision: v.number(), ...options },
  handler: async (ctx, { owner, revision, ...settings }) => {
    if (!owner.trim() || !settings.voice.trim()) throw new ConvexError(400);
    const row = await findPreferences(ctx, owner);
    if (revision !== (row?.revision ?? 0)) throw new ConvexError(409);
    const next = { ...settings, revision: revision + 1 };
    if (row) await ctx.db.patch("preferences", row._id, { ...next, language: settings.language });
    else await ctx.db.insert("preferences", { owner, ...next });
    return next;
  },
});

export const file = internalQuery({
  args: { ...ownerArgs, index: v.number() },
  handler: async (ctx, args) => {
    const job = await owned(ctx, args);
    if (
      job.status === "cancelled" ||
      !Number.isSafeInteger(args.index) ||
      (args.index < FINAL && args.index !== POSTER) ||
      args.index >= job.segments.length ||
      (args.index < 0 && job.status !== "complete")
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
      if (job.chapter) {
        const id = ctx.db.normalizeId("paths", job.chapter.id);
        const path = id && (await ctx.db.get("paths", id));
        const part = path?.chapters[job.chapter.index];
        if (path && path.owner === job.owner && part?.jobId === job._id) {
          part.jobId = null;
          await ctx.db.patch("paths", path._id, { chapters: path.chapters, updatedAt: Date.now() });
        }
      }
      await ctx.db.patch("jobs", job._id, {
        ...released,
        status: "cancelled",
        ready: false,
        due: undefined,
        error: undefined,
        details: undefined,
        chapter: undefined,
        title: undefined,
        checkpoint: undefined,
        hasPoster: undefined,
        sceneEnds: undefined,
        sourceIds: undefined,
        segments: [],
        totalSeconds: undefined,
        updatedAt: Date.now(),
      });
      await ctx.scheduler.runAfter(0, internal.storage.purge, { job: job._id });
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
    const source = await readFile(ctx, id, job.checkpoint ? CHECKPOINT : SOURCE);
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
    return {
      id,
      attempt,
      lease,
      kind: job.kind,
      source,
      segments: job.segments,
      checkpoint: job.checkpoint ?? false,
      title: job.title ?? null,
    };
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
  args: {
    ...leaseArgs,
    totalSeconds: v.number(),
    title: v.optional(v.string()),
    sceneEnds: v.optional(v.array(v.number())),
    sourceIds,
    checkpoint: v.optional(fileRef),
  },
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    const { totalSeconds, title, sceneEnds, sourceIds } = args;
    if (!positive(totalSeconds)) throw new ConvexError(400);
    if (
      sceneEnds &&
      (!sceneEnds.length ||
        sceneEnds.some((t, i) => !positive(t) || (i > 0 && t <= sceneEnds[i - 1])) ||
        Math.abs(sceneEnds.at(-1)! - totalSeconds) > EPSILON)
    )
      throw new ConvexError(400);
    if (
      (job.totalSeconds !== undefined && job.totalSeconds !== totalSeconds) ||
      (job.title !== undefined && title !== undefined && job.title !== title) ||
      (job.sceneEnds &&
        sceneEnds &&
        (job.sceneEnds.length !== sceneEnds.length ||
          job.sceneEnds.some((t, i) => t !== sceneEnds[i])))
    ) {
      throw new ConvexError(409);
    }
    if (sourceIds) {
      const selected = job.details?.study?.concepts;
      if (!selected || sourceIds.length !== (sceneEnds ?? job.sceneEnds)?.length)
        throw new ConvexError(400);
      if (job.sourceIds && JSON.stringify(job.sourceIds) !== JSON.stringify(sourceIds))
        throw new ConvexError(409);
      const allowed = new Set(selected);
      for (const group of sourceIds) {
        if (
          !group.length ||
          group.some((id) => !conceptId.test(id) || (allowed.size > 0 && !allowed.has(id)))
        )
          throw new ConvexError(400);
      }
    }
    if (args.checkpoint) {
      if (job.kind !== "generate") throw new ConvexError(409);
      const previous = await findFile(ctx, job._id, CHECKPOINT);
      await publish(ctx, job._id, CHECKPOINT, args.checkpoint, previous);
    }
    await ctx.db.patch("jobs", job._id, {
      checkpoint: args.checkpoint ? true : job.checkpoint,
      totalSeconds,
      title: title ?? job.title,
      sceneEnds: sceneEnds ?? job.sceneEnds,
      sourceIds: sourceIds ?? job.sourceIds,
      updatedAt: Date.now(),
    });
    return { ok: true };
  },
});

export const segment = internalMutation({
  args: { ...leaseArgs, index: v.number(), duration: v.number(), file: fileRef, cueMaps },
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
      await publish(ctx, job._id, index, args.file, undefined, args.cueMaps);
      await ctx.db.patch("jobs", job._id, {
        segments: [...job.segments, args.duration],
        updatedAt: Date.now(),
      });
    }
    return { ok: true };
  },
});

export const finish = internalMutation({
  args: { ...leaseArgs, file: fileRef, poster: v.optional(fileRef) },
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    if (
      !job.segments.length ||
      (job.kind === "generate" && !job.checkpoint) ||
      job.totalSeconds === undefined ||
      Math.abs(duration(job) - job.totalSeconds) > EPSILON
    )
      throw new ConvexError(409);
    if (args.poster) {
      if (args.poster.size > 512 * 1024) throw new ConvexError(400);
      await publish(ctx, job._id, POSTER, args.poster);
    }
    await publish(ctx, job._id, FINAL, args.file);
    await ctx.db.patch("jobs", job._id, {
      ...released,
      status: "complete",
      hasPoster: !!args.poster,
      updatedAt: Date.now(),
    });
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
  if ((job.kind === "render" || job.checkpoint) && job.attempt < 3) {
    await enqueue(ctx, job._id, Date.now() + job.attempt * 1000);
  } else {
    await ctx.db.patch("jobs", job._id, {
      ...released,
      status: "failed",
      updatedAt: Date.now(),
      error: job.kind === "render" || job.checkpoint ? "render_failed" : "generation_failed",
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
