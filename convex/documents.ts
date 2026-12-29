/** Immutable source notes with owner-local de-duplication. */
import { ConvexError, v } from "convex/values";
import { internal } from "./_generated/api";
import type { Doc, Id } from "./_generated/dataModel";
import { internalMutation, internalQuery, type MutationCtx, type QueryCtx } from "./_generated/server";
import { fileRef } from "./schema";
import { download, verifyUpload } from "./storage";

const ownerArgs = { owner: v.string(), id: v.string() };

export async function ownedDocument(ctx: QueryCtx, { owner, id }: { owner: string; id: string }) {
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
    return rows.map((row) => row.status === "ready" ? { ...summary(row), status: "ready" } : summary(row));
  },
});

export const document = internalQuery({
  args: ownerArgs,
  handler: async (ctx, args) => {
    const { _id, title, status } = await ownedDocument(ctx, args);
    return {
      title,
      status: status ?? "idle",
      ...(await sources(ctx, _id)),
      ...(status === "ready"
        ? { analysis: await download(ctx, await storedFile(ctx, _id, "analysis")) }
        : {}),
    };
  },
});

async function purgeCards(ctx: MutationCtx, document: Id<"documents">) {
  const cards = await ctx.db.query("revisionCards")
    .withIndex("by_document", (q) => q.eq("document", document)).take(32);
  for (const card of cards) await ctx.db.delete("revisionCards", card._id);
  if (cards.length === 32)
    await ctx.scheduler.runAfter(0, internal.documents.purgePractice, { document });
}

export const purgePractice = internalMutation({
  args: { document: v.id("documents") },
  handler: async (ctx, { document }): Promise<void> => {
    if (!(await ctx.db.get("documents", document))) await purgeCards(ctx, document);
  },
});

export const deleteDocument = internalMutation({
  args: ownerArgs,
  handler: async (ctx, args) => {
    const { _id } = await ownedDocument(ctx, args);
    const files = await ctx.db
      .query("documentFiles")
      .withIndex("by_document_kind", (q) => q.eq("document", _id))
      .collect();
    for (const file of files) {
      await ctx.storage.delete(file.data.storageId);
      await ctx.db.delete("documentFiles", file._id);
    }
    await ctx.db.delete("documents", _id);
    await purgeCards(ctx, _id);
    return { deleted: true };
  },
});

async function sources(ctx: QueryCtx, id: Id<"documents">) {
  return {
    pdf: await download(ctx, await storedFile(ctx, id, "pdf")),
    parsed: await download(ctx, await storedFile(ctx, id, "parsed")),
  };
}

// A fresh document can authorize exactly one analysis. Losing a response at
// any point after claim must never submit a second paid OCR or planning call.
export const analyzeDocument = internalMutation({
  args: { ...ownerArgs, language: v.string() },
  handler: async (ctx, args) => {
    const row = await ownedDocument(ctx, args);
    if (row.status) return { status: row.status };
    if (!args.language.trim()) throw new ConvexError(400);
    await ctx.db.patch("documents", row._id, { status: "queued", language: args.language });
    return { status: "queued" };
  },
});

const LEASE_MS = 120_000;
const leaseArgs = { id: v.string(), lease: v.string() };
const released = { lease: undefined, expires: undefined };

export const claimDocument = internalMutation({
  args: { lease: v.string() },
  handler: async (ctx, { lease }) => {
    const row = await ctx.db
      .query("documents")
      .withIndex("by_status_expiry", (q) => q.eq("status", "queued"))
      .first();
    if (!row) return null;
    if (!row.language) throw new ConvexError(409);
    await ctx.db.patch("documents", row._id, {
      status: "running",
      lease,
      expires: Date.now() + LEASE_MS,
    });
    return {
      id: row._id,
      owner: row.owner,
      language: row.language,
      lease,
      ...(await sources(ctx, row._id)),
    };
  },
});

async function active(ctx: QueryCtx, args: { id: string; lease: string }) {
  const id = ctx.db.normalizeId("documents", args.id);
  const row = id && (await ctx.db.get("documents", id));
  if (
    !row ||
    row.status !== "running" ||
    row.lease !== args.lease ||
    (row.expires ?? 0) <= Date.now()
  )
    throw new ConvexError(409);
  return row._id;
}

export const heartbeatDocument = internalMutation({
  args: leaseArgs,
  handler: async (ctx, args) => {
    const id = await active(ctx, args);
    await ctx.db.patch("documents", id, { expires: Date.now() + LEASE_MS });
    return { active: true };
  },
});

export const finishDocument = internalMutation({
  args: { ...leaseArgs, analysis: v.optional(fileRef) },
  handler: async (ctx, args) => {
    const id = await active(ctx, args);
    if (args.analysis) {
      await verifyUpload(ctx, args.analysis, false);
      await ctx.db.insert("documentFiles", { document: id, kind: "analysis", data: args.analysis });
    }
    const status = args.analysis ? "ready" : "failed";
    await ctx.db.patch("documents", id, { status, ...released });
    return { status };
  },
});

export const expire = internalMutation({
  args: {},
  handler: async (ctx) => {
    const now = Date.now();
    const batch = await ctx.db
      .query("documents")
      .withIndex("by_status_expiry", (q) => q.eq("status", "running").lte("expires", now))
      .take(64);
    for (const row of batch)
      await ctx.db.patch("documents", row._id, { status: "failed", ...released });
    return batch.length;
  },
});
