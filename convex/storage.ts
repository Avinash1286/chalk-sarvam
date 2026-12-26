import { ConvexError, v } from "convex/values";
import { internal } from "./_generated/api";
import type { Doc, Id } from "./_generated/dataModel";
import type { MutationCtx, QueryCtx } from "./_generated/server";
import { internalMutation } from "./_generated/server";

type FileRef = Doc<"files">["data"];

export const upload = internalMutation({
  args: {},
  handler: async (ctx) => ({ url: await ctx.storage.generateUploadUrl() }),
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
    if (files.length > batchSize) await ctx.scheduler.runAfter(0, internal.storage.purge, { job });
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
) {
  if (existing && (existing.sha256 !== data.sha256 || existing.size !== data.size)) {
    throw new ConvexError(409);
  }
  if (existing?.storageId === data.storageId) return;
  const stored = await ctx.db.system.get("_storage", data.storageId);
  // An earlier retry can already have disposed of the duplicate upload.
  if (!stored && existing) return;
  if (
    !stored ||
    data.size < 1 ||
    data.size !== stored.size ||
    data.sha256 !== base64(stored.sha256)
  ) {
    throw new ConvexError(409);
  }
  const bound = await ctx.db
    .query("files")
    .withIndex("by_storage", (q) => q.eq("data.storageId", data.storageId))
    .first();
  if (bound) throw new ConvexError(409);
  // Only discard an unbound duplicate of this exact owner's committed file.
  if (existing) await ctx.storage.delete(data.storageId);
  else await ctx.db.insert("files", { job, index, data });
}
