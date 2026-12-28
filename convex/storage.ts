import { ConvexError, v } from "convex/values";
import { internal } from "./_generated/api";
import type { Doc, Id } from "./_generated/dataModel";
import type { MutationCtx, QueryCtx } from "./_generated/server";
import { internalMutation, internalQuery } from "./_generated/server";

type FileRef = Doc<"files">["data"];

export const upload = internalMutation({
  args: {},
  handler: async (ctx) => ({ url: await ctx.storage.generateUploadUrl() }),
});

async function binding(ctx: QueryCtx, id: Id<"_storage">) {
  for (const table of ["files", "documentFiles"] as const) {
    const linked = await ctx.db
      .query(table)
      .withIndex("by_storage", (q) => q.eq("data.storageId", id))
      .first();
    if (linked) return true;
  }
  return false;
}

// Only for a dedicated deployment where every retained object has a binding.
// Upload URLs can outlive the process that requested them, so scan
// actual object creation times, including uploads whose response was lost.
const GRACE_MS = 24 * 60 * 60 * 1000;
const PAGE_SIZE = 64;

async function scanPage(ctx: QueryCtx) {
  const checkpoint = await ctx.db.query("storageScan").unique();
  const from = checkpoint?.from ?? 0;
  const cursor = checkpoint?.cursor ?? null;
  const cutoff = Date.now() - GRACE_MS;
  const before = checkpoint && cursor !== null ? checkpoint.before : cutoff;
  if (before > cutoff || from > before) throw new Error("Invalid storage scan time range.");
  const batch = await ctx.db.system
    .query("_storage")
    .withIndex("by_creation_time", (q) => q.gte("_creationTime", from).lt("_creationTime", before))
    .paginate({ cursor, numItems: PAGE_SIZE, maximumRowsRead: PAGE_SIZE });
  const abandoned = [];
  for (const file of batch.page) {
    if (!(await binding(ctx, file._id))) abandoned.push(file);
  }
  return {
    checkpoint,
    // Once published, a file and its binding are always removed together.
    // Advance the lower bound to avoid repeatedly reading the entire library.
    next: batch.isDone
      ? { from: before, before, cursor: null }
      : { from, before, cursor: batch.continueCursor },
    abandoned,
    stats: {
      scanned: batch.page.length,
      abandoned: abandoned.length,
      bytes: abandoned.reduce((sum, file) => sum + file.size, 0),
      more: !batch.isDone,
    },
  };
}

// An operator can preview the next batch without enabling deletion or moving the cursor.
export const audit = internalQuery({
  args: {},
  handler: async (ctx) => (await scanPage(ctx)).stats,
});

export const sweep = internalMutation({
  args: {},
  handler: async (ctx) => {
    if (process.env.CHALK_DEDICATED_STORAGE !== "1") return { enabled: false };
    // Read each binding in this mutation so concurrent publication conflicts.
    // If deletion wins, publish() rejects the missing object before binding it.
    const { checkpoint, next, abandoned, stats } = await scanPage(ctx);
    for (const file of abandoned) await ctx.storage.delete(file._id);
    if (checkpoint) await ctx.db.replace("storageScan", checkpoint._id, next);
    else await ctx.db.insert("storageScan", next);
    return { enabled: true, ...stats };
  },
});

// Jobs are fenced before scheduling. Each batch commits storage and metadata
// deletion together with the next wakeup, even for a long event playlist.
export const purge = internalMutation({
  args: { job: v.id("jobs") },
  handler: async (ctx, { job }): Promise<void> => {
    if ((await ctx.db.get("jobs", job))?.status !== "cancelled") return;
    const batchSize = 16;
    const files = await ctx.db
      .query("files")
      .withIndex("by_job_index", (q) => q.eq("job", job))
      .take(batchSize + 1);
    for (const file of files.slice(0, batchSize)) {
      const storageId = file.data.storageId;
      if (await ctx.db.system.get("_storage", storageId)) await ctx.storage.delete(storageId);
      await ctx.db.delete("files", file._id);
    }
    const cards = await ctx.db
      .query("revisionCards")
      .withIndex("by_source", (q) => q.eq("job", job))
      .take(batchSize);
    for (const card of cards) await ctx.db.delete("revisionCards", card._id);
    if (files.length > batchSize || cards.length === batchSize)
      await ctx.scheduler.runAfter(0, internal.storage.purge, { job });
  },
});

export async function findFile(ctx: QueryCtx, job: Id<"jobs">, index: number) {
  return (
    await ctx.db
      .query("files")
      .withIndex("by_job_index", (q) => q.eq("job", job).eq("index", index))
      .unique()
  )?.data;
}

export async function readFile(ctx: QueryCtx, job: Id<"jobs">, index: number) {
  const data = await findFile(ctx, job, index);
  if (!data) throw new ConvexError(404);
  return download(ctx, data);
}

export async function download(ctx: QueryCtx, data: FileRef) {
  const url = await ctx.storage.getUrl(data.storageId);
  if (!url) throw new ConvexError(404);
  return { url, sha256: data.sha256, size: data.size };
}

// The wire contract uses standard padded base64. Convex's documented system
// table encoding is hexadecimal, but some deployments return base64 directly.
function base64(hash: string): string {
  if (!/^[0-9a-f]{64}$/i.test(hash)) return hash;
  let binary = "";
  for (let i = 0; i < hash.length; i += 2) {
    binary += String.fromCharCode(parseInt(hash.slice(i, i + 2), 16));
  }
  return btoa(binary);
}

export async function publish(
  ctx: MutationCtx,
  job: Id<"jobs">,
  index: number,
  data: FileRef,
  existing?: FileRef,
  cueMaps?: Doc<"files">["cueMaps"],
) {
  if (existing && (existing.sha256 !== data.sha256 || existing.size !== data.size)) {
    throw new ConvexError(409);
  }
  if (existing?.storageId === data.storageId) return;
  if (!(await verifyUpload(ctx, data, !!existing))) return;
  // Only discard an unbound duplicate of this exact owner's committed file.
  if (existing) await ctx.storage.delete(data.storageId);
  else await ctx.db.insert("files", { job, index, data, cueMaps });
}

// Call from the mutation that binds the upload. Never share a storage object
// between owners, documents or lessons, even if the bytes are identical.
export async function verifyUpload(ctx: MutationCtx, data: FileRef, duplicate: boolean) {
  const stored = await ctx.db.system.get("_storage", data.storageId);
  // An earlier retry can already have disposed of the duplicate upload.
  if (!stored && duplicate) return false;
  if (
    !stored ||
    data.size < 1 ||
    data.size !== stored.size ||
    data.sha256 !== base64(stored.sha256)
  ) {
    throw new ConvexError(409);
  }
  if (await binding(ctx, data.storageId)) throw new ConvexError(409);
  return true;
}
