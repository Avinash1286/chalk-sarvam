import { ConvexError, v } from "convex/values";
import { internal } from "./_generated/api";
import type { Doc, Id } from "./_generated/dataModel";
import { internalMutation, internalQuery } from "./_generated/server";
import type { MutationCtx, QueryCtx } from "./_generated/server";
import { ownedDocument } from "./documents";
import { beforeMedia, canResume } from "./jobState";
import { ownedPath, requireChapter } from "./paths";
import { chapterRef, cueMaps, details, failure, fileRef, kind, options, sourceIds } from "./schema";
import { findFile, publish, readFile } from "./storage";

const LEASE_MS = 45_000;
const EPSILON = 0.05;
// An independently muxed board is frame-aligned. A 40 ms tail is real media.
const EXACT_EPSILON = 1e-6;
const SOURCE = -2;
const FINAL = -1;
const POSTER = -3;
const CHECKPOINT = -4;
const ownerArgs = { id: v.string(), owner: v.string() };
const leaseArgs = { id: v.string(), lease: v.string() };
const released = {
  lease: undefined, worker: undefined, expires: undefined, streamPlayable: undefined,
};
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
    leaseExpired: undefined,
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
      job.supersededBy ||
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

function intent(ctx: QueryCtx, owner: string, key: string) {
  return ctx.db
    .query("jobs")
    .withIndex("by_owner_key", (q) => q.eq("owner", owner).eq("key", key))
    .unique();
}

async function queueJob(
  ctx: MutationCtx,
  request: Pick<Doc<"jobs">, "owner" | "key" | "kind" | "details" | "chapter">,
  path?: Doc<"paths">,
) {
  const now = Date.now();
  const id = await ctx.db.insert("jobs", {
    ...request,
    status: "queued",
    ready: false,
    createdAt: now,
    updatedAt: now,
    attempt: 0,
    segments: [],
  });
  if (path && request.chapter) {
    requireChapter(path, request.chapter.index).jobId = id;
    await ctx.db.patch("paths", path._id, { chapters: path.chapters, updatedAt: now });
  }
  await enqueue(ctx, id, now);
  return id;
}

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
    const row = await intent(ctx, owner, key);
    if (row) {
      if ((row.details?.model ?? "sarvam-105b") !== (details?.model ?? "sarvam-105b"))
        throw new ConvexError(409);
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
    const id = await queueJob(ctx, { owner, key, kind, details, chapter }, path);
    await publish(ctx, id, SOURCE, source);
    return { id, status: "queued" };
  },
});

// A retry is a new paid intent. Never let a stale tab reissue a more recent
// attempt. The gateway alone can attest to a legacy worker's private receipts.
export const retryChapter = internalMutation({
  args: {
    ...ownerArgs,
    key: v.string(),
    chapter: chapterRef,
    verifiedPlanInvalid: v.optional(v.literal(true)),
  },
  handler: async (ctx, { owner, id, key, chapter, verifiedPlanInvalid }) => {
    if (!owner.trim() || !key.trim()) throw new ConvexError(400);
    const failed = await owned(ctx, { owner, id });
    const path = await ownedPath(ctx, { owner, id: chapter.id });
    const part = requireChapter(path, chapter.index);
    if (failed.status !== "failed") throw new ConvexError(409);
    const prior = await intent(ctx, owner, key);
    if (prior) {
      if (
        failed.supersededBy !== prior._id || prior.status === "cancelled" ||
        part.jobId !== prior._id || prior.chapter?.id !== path._id ||
        prior.chapter.index !== chapter.index
      ) throw new ConvexError(409);
      return { id: prior._id, status: prior.status };
    }
    const rejected = failed.error === "plan_invalid" ||
      (failed.error === "generation_failed" && verifiedPlanInvalid);
    if (
      part.jobId !== failed._id || failed.supersededBy ||
      failed.chapter?.id !== path._id || failed.chapter.index !== chapter.index ||
      !failed.details || failed.details.study || failed.details.language !== path.language ||
      failed.ready || failed.lease !== undefined || failed.expires !== undefined ||
      failed.leaseExpired || !beforeMedia(failed) || !rejected
    ) throw new ConvexError(409);

    // There must be exactly one bound input and no checkpoint or published
    // output. Transfer its binding atomically so cancellation can only purge
    // the new job's input when the owner actually deletes that job.
    const files = await ctx.db.query("files")
      .withIndex("by_job_index", (q) => q.eq("job", failed._id)).take(2);
    if (
      files.length !== 1 || files[0].index !== SOURCE ||
      !(await ctx.db.system.get("_storage", files[0].data.storageId))
    ) throw new ConvexError(409);
    const next = await queueJob(ctx, {
      owner, key, kind: "generate", details: failed.details, chapter,
    }, path);
    await ctx.db.patch("files", files[0]._id, { job: next });
    // Preserve the failed attempt and its receipt identity without keeping
    // another copy of the learner's private request after deletion.
    await ctx.db.patch("jobs", failed._id, {
      supersededBy: next, details: undefined, chapter: undefined,
    });
    return { id: next, status: "queued" };
  },
});

// Expose the same private metadata in both views, never the lease or storage IDs.
function summary(job: Doc<"jobs">) {
  return {
    id: job._id,
    status: job.status,
    kind: job.kind,
    // Older lessons predate the model selector and were authored with 105B.
    details: job.details ? { ...job.details, model: job.details.model ?? "sarvam-105b" } : null,
    title: job.title ?? null,
    hasPoster: job.hasPoster ?? false,
    canResume: canResume(job),
    assetsReady: job.kind === "render" || !!job.checkpoint,
    sceneEnds: job.sceneEnds ?? [],
    ...(job.details?.study && job.sourceIds
      ? { sourceIds: job.sourceIds.slice(0, job.sceneEnds?.length ?? 0) }
      : {}),
    ...(job.streamClock === "provisional" ? { provisional: true } : {}),
    ...(job.streamClock
      ? { streamPlayable: job.status === "complete" || !!job.streamPlayable }
      : {}),
    segments: job.segments,
    totalSeconds: job.streamClock === "provisional"
      ? Math.max(job.totalSeconds ?? 0, job.sceneEnds?.at(-1) ?? 0, duration(job))
      : job.totalSeconds ?? null,
    error: job.error ?? null,
    ...(job.leaseExpired && { leaseExpired: true }),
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
async function completedLesson(ctx: QueryCtx, job: Doc<"jobs">, scene: number, atMs: number) {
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
    atMs,
    scene,
    heading: scenes[scene - 1].regions.find(r => r.title && r.atMs <= atMs)?.text ?? "",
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
  return {
    scene: previous.length + 1, start: previous.at(-1) ?? 0,
    previousStart: previous.at(-2) ?? 0, published,
  };
}

function segmentAt(job: Doc<"jobs">, start: number) {
  let end = 0;
  return job.segments.findIndex((seconds) => {
    end += seconds;
    return Math.round(end * 1000) > start;
  });
}

export const context = internalQuery({
  args: { ...ownerArgs, atMs: v.number(), teachBack: v.optional(v.literal(true)) },
  handler: async (ctx, args) => {
    const job = await owned(ctx, args);
    const { atMs } = args;
    const { scene, start, previousStart, published } = sceneAt(job, atMs);
    if (args.teachBack) return completedLesson(ctx, job, scene, atMs);
    const readSegment = (index: number) => ctx.db
      .query("files")
      .withIndex("by_job_index", (q) => q.eq("job", job._id).eq("index", index))
      .unique();
    const index = segmentAt(job, start);
    const file = await readSegment(index);
    const map = file?.cueMaps?.find((m) => m.scene === scene && m.startMs === start);
    const spoken = (map?.cues ?? []).filter((c) => c.startMs <= atMs);
    const phrases = spoken.map((c) =>
      c.words.filter((w) => w.atMs <= atMs).map((w) => w.text).join(" "),
    );
    const visible = (map?.regions ?? []).filter((r) => r.atMs <= atMs);
    // At a cut a learner may have heard only the first word of the new scene.
    // Keep the preceding spoken phrase separate from this scene's practice data.
    let previousPhrase = "";
    if (scene > 1 && spoken.length < 2) {
      const previousIndex = segmentAt(job, previousStart);
      const previous = previousIndex === index ? file : await readSegment(previousIndex);
      const prior = previous?.cueMaps?.find(m => m.scene === scene - 1 && m.startMs === previousStart);
      previousPhrase = prior?.cues.findLast(c => c.startMs < start && c.words.length)
        ?.words.filter(w => w.atMs < start).map(w => w.text).join(" ").trim() ?? "";
    }
    return {
      atMs,
      title: job.title || "Saved lesson",
      language: job.details?.language ?? map?.language ?? "en-IN",
      scene,
      heading: visible.find((r) => r.title)?.text ?? "",
      phrase: phrases.at(-1) ?? "",
      history: phrases.slice(0, -1),
      ...(previousPhrase ? { previousPhrase } : {}),
      ...(job.details?.study ? { hasNotes: true } : {}),
      startMs: spoken.at(-1)?.startMs ?? map?.startMs ?? atMs,
      endMs: Math.min(spoken.at(-1)?.endMs ?? map?.startMs ?? atMs, published),
      regions: visible.map(({ id, kind, text, cue, box, atMs }) => ({
        id, kind, box, atMs, label: text ?? phrases[cue ?? -1] ?? "",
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
      .filter((q) => q.and(
        q.neq(q.field("status"), "cancelled"), q.eq(q.field("supersededBy"), undefined),
      ))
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
    const { revision, seconds, pace, quality, voice, language, model } = row;
    return { revision, seconds, pace, quality, voice, language, model };
  },
});

export const savePreferences = internalMutation({
  args: { owner: v.string(), revision: v.number(), ...options },
  handler: async (ctx, { owner, revision, ...settings }) => {
    if (!owner.trim() || !settings.voice.trim()) throw new ConvexError(400);
    const row = await findPreferences(ctx, owner);
    if (revision !== (row?.revision ?? 0)) throw new ConvexError(409);
    // Older Studio clients send a full settings update without the model field.
    const next = { ...settings, model: settings.model ?? row?.model, revision: revision + 1 };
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
        leaseExpired: undefined,
        details: undefined,
        chapter: undefined,
        title: undefined,
        checkpoint: undefined,
        hasPoster: undefined,
        sceneEnds: undefined,
        sourceIds: undefined,
        segments: [],
        totalSeconds: undefined,
        streamClock: undefined,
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
      streamPlayable: undefined,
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

// A forecast belongs to the current worker attempt. Uploads and readiness
// race independently, so approval can precede the first visible fragment.
export const playable = internalMutation({
  args: leaseArgs,
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    if (!job.streamClock) throw new ConvexError(409);
    if (!job.streamPlayable) {
      await ctx.db.patch("jobs", job._id, { streamPlayable: true, updatedAt: Date.now() });
    }
    return { ok: true };
  },
});

export const start = internalMutation({
  args: {
    ...leaseArgs,
    totalSeconds: v.number(),
    title: v.optional(v.string()),
    sceneEnds: v.optional(v.array(v.number())),
    incremental: v.optional(v.boolean()),
    sourceIds,
    checkpoint: v.optional(fileRef),
  },
  handler: async (ctx, args) => {
    const job = await active(ctx, args);
    const { totalSeconds, title, sceneEnds, sourceIds, incremental = false } = args;
    const opening = incremental && sceneEnds?.length === 0;
    const completing = job.streamClock === "provisional" && !opening;
    if (!positive(totalSeconds) || (incremental && !sceneEnds)) throw new ConvexError(400);
    if (opening && (args.checkpoint || job.kind !== "generate")) throw new ConvexError(400);
    if (
      !opening && sceneEnds &&
      (!sceneEnds.length ||
        sceneEnds.some((t, i) => !positive(t) || (i > 0 && t <= sceneEnds[i - 1])) ||
        Math.abs(sceneEnds.at(-1)! - totalSeconds) > (incremental ? EXACT_EPSILON : EPSILON))
    )
      throw new ConvexError(400);
    if (
      (job.totalSeconds !== undefined && !!job.streamClock !== incremental) ||
      (job.totalSeconds !== undefined && !completing && job.totalSeconds !== totalSeconds) ||
      (job.title !== undefined && title !== undefined && job.title !== title) ||
      (opening && job.streamClock === "exact") ||
      (!opening && job.sceneEnds && sceneEnds &&
        ((!completing && job.sceneEnds.length !== sceneEnds.length) ||
          job.sceneEnds.some((t, i) => t !== sceneEnds[i])))
    ) {
      throw new ConvexError(409);
    }
    // A provisional target is a forecast. The final timeline must extend the
    // scene cuts already attached to published media, without changing any.
    if (incremental && !opening &&
        (duration(job) > totalSeconds + EXACT_EPSILON ||
         (job.sourceIds && job.sourceIds.length !== sceneEnds?.length)))
      throw new ConvexError(409);
    if (sourceIds) {
      const selected = job.details?.study?.concepts;
      if (!selected || !sourceIds.length ||
          (!opening && sourceIds.length !== (sceneEnds ?? job.sceneEnds)?.length))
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
      streamClock: incremental ? (opening ? "provisional" : "exact") : undefined,
      sceneEnds: opening ? job.sceneEnds ?? [] : sceneEnds ?? job.sceneEnds,
      sourceIds: sourceIds ?? job.sourceIds,
      updatedAt: Date.now(),
    });
    return { ok: true };
  },
});

// Independent boards can have short final fragments. A scene owns its first
// segment's cue map, so retain its cut in the very same transaction as the TS.
function appendClock(
  job: Doc<"jobs">,
  seconds: number,
  maps: Doc<"files">["cueMaps"],
) {
  const start = duration(job);
  if (job.streamClock !== "provisional" && start + seconds > job.totalSeconds! + EPSILON)
    throw new ConvexError(409);
  if (!job.streamClock) return job.sceneEnds;

  const startMs = Math.round(start * 1000);
  const stopMs = Math.round((start + seconds) * 1000);
  if (seconds > 3 || stopMs <= startMs || (maps && maps.length > 1))
    throw new ConvexError(400);
  const ends = job.sceneEnds ?? [];
  const index = ends.findIndex(t => Math.round(t * 1000) > startMs);
  const next = index < 0 ? ends.length : index;
  const atCut = Math.round((ends[next - 1] ?? 0) * 1000) === startMs;
  const map = maps?.[0];
  if (map && (!atCut || map.scene !== next + 1 || map.startMs !== startMs))
    throw new ConvexError(409);
  const endMs = next < ends.length ? Math.round(ends[next] * 1000) : map?.endMs;
  if (endMs === undefined || !Number.isSafeInteger(endMs) ||
      stopMs > endMs || (map?.endMs !== undefined && map.endMs !== endMs))
    throw new ConvexError(409);
  if (next < ends.length) return ends;
  if (job.streamClock !== "provisional" || (job.sourceIds && next >= job.sourceIds.length))
    throw new ConvexError(409);
  return [...ends, endMs / 1000];
}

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
      const sceneEnds = appendClock(job, args.duration, args.cueMaps);
      await publish(ctx, job._id, index, args.file, undefined, args.cueMaps);
      await ctx.db.patch("jobs", job._id, {
        sceneEnds,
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
      job.streamClock === "provisional" ||
      (job.kind === "generate" && !job.checkpoint) ||
      job.totalSeconds === undefined ||
      Math.abs(duration(job) - job.totalSeconds) > (job.streamClock ? EXACT_EPSILON : EPSILON)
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
    if (args.error === "plan_invalid" && !beforeMedia(job)) throw new ConvexError(409);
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
  // Only a saved bundle can be replayed without a new provider submission.
  // Never put a missing source back at the head of the ready queue.
  const replay = job.kind === "render" || !!job.checkpoint;
  if (replay) {
    const source = await findFile(ctx, job._id, job.checkpoint ? CHECKPOINT : SOURCE);
    if (source && await ctx.db.system.get("_storage", source.storageId)) {
      // Only the watchdog/cron handles interrupted leases. Back off from one
      // second to fifteen minutes, keeping one fenced, cancellable wake per job.
      const delay = Math.min(15 * 60_000, 1_000 * 2 ** (job.attempt - 1));
      await enqueue(ctx, job._id, Date.now() + delay);
      return;
    }
  }
  await ctx.db.patch("jobs", job._id, {
    ...released,
    status: "failed",
    updatedAt: Date.now(),
    leaseExpired: replay ? undefined : true,
    error: replay ? "source_invalid" : "generation_failed",
  });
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
