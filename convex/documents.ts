/** Immutable source notes with owner-local de-duplication. */
import { ConvexError, v } from "convex/values";
import type { Doc, Id } from "./_generated/dataModel";
import { internalMutation, internalQuery, type QueryCtx } from "./_generated/server";
import { fileRef } from "./schema";
import { download, verifyUpload } from "./storage";

const ownerArgs = { owner: v.string(), id: v.string() };

async function owned(ctx: QueryCtx, { owner, id }: { owner: string; id: string }) {
  const key = ctx.db.normalizeId("documents", id);
  const row = key && (await ctx.db.get("documents", key));
  if (!row || row.owner !== owner) throw new ConvexError(404);
  return row;
}

async function storedFile(
  ctx: QueryCtx,
  document: Id<"documents">,
  kind: Doc<"documentFiles">["kind"],
) {
  const file = await ctx.db
    .query("documentFiles")
    .withIndex("by_document_kind", (q) => q.eq("document", document).eq("kind", kind))
    .unique();
  if (!file) throw new ConvexError(404);
  return file.data;
}

function summary({ _id: id, _creationTime: createdAt, title, pages }: Doc<"documents">) {
  return { id, createdAt, title, pages };
}

export const putDocument = internalMutation({
  args: { owner: v.string(), pdf: fileRef, parsed: fileRef, pages: v.number(), title: v.string() },
  handler: async (ctx, args) => {
    const { owner, pdf, parsed, pages, title } = args;
    if (!owner || !title.trim() || !Number.isSafeInteger(pages) || pages < 1)
      throw new ConvexError(400);
    if (pdf.storageId === parsed.storageId) throw new ConvexError(409);
    const digest = pdf.sha256;
    const prior = await ctx.db
      .query("documents")
      .withIndex("by_owner_digest", (q) => q.eq("owner", owner).eq("digest", digest))
      .unique();
    const id = prior?._id ?? (await ctx.db.insert("documents", { owner, title, pages, digest }));
    for (const kind of ["pdf", "parsed"] as const) {
      const data = args[kind];
      if (prior) {
        const existing = await storedFile(ctx, id, kind);
        // An identical PDF always keeps its first snapshot, even after a parser upgrade.
        if (existing.storageId === data.storageId) {
          if (data.sha256 !== existing.sha256 || data.size !== existing.size)
            throw new ConvexError(409);
          continue;
        }
        if (await verifyUpload(ctx, data, true)) await ctx.storage.delete(data.storageId);
      } else {
        await verifyUpload(ctx, data, false);
        await ctx.db.insert("documentFiles", { document: id, kind, data });
      }
    }
    return summary(prior ?? (await ctx.db.get("documents", id))!);
  },
});

export const documents = internalQuery({
  args: { owner: v.string() },
  handler: async (ctx, { owner }) => {
    const rows = await ctx.db
      .query("documents")
      .withIndex("by_owner", (q) => q.eq("owner", owner))
      .order("desc")
      .take(100);
    return rows.map(summary);
  },
});

export const document = internalQuery({
  args: ownerArgs,
  handler: async (ctx, args) => {
    const { _id, title } = await owned(ctx, args);
    return {
      title,
      pdf: await download(ctx, await storedFile(ctx, _id, "pdf")),
      parsed: await download(ctx, await storedFile(ctx, _id, "parsed")),
    };
  },
});

export const deleteDocument = internalMutation({
  args: ownerArgs,
  handler: async (ctx, args) => {
    const { _id } = await owned(ctx, args);
    const files = await ctx.db
      .query("documentFiles")
      .withIndex("by_document_kind", (q) => q.eq("document", _id))
      .collect();
    for (const file of files) {
      await ctx.storage.delete(file.data.storageId);
      await ctx.db.delete("documentFiles", file._id);
    }
    await ctx.db.delete("documents", _id);
    return { deleted: true };
  },
});
