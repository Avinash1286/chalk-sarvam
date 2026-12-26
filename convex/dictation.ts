import { ConvexError, v } from "convex/values";
import { internalMutation, internalQuery } from "./_generated/server";
import { languageCode } from "./dictationSchema";

const queueMs = 6_000;
const processingMs = 17_000;
const resultMs = 60_000;
const duplicateWindowMs = 24 * 60 * 60_000;

// The gateway sends a digest of the idempotency key, never the supplied key itself.
export const dictate = internalMutation({
  args: {
    owner: v.string(),
    key: v.string(),
    language: languageCode,
    sha256: v.string(),
    audio: v.bytes(),
  },
  handler: async (ctx, { owner, key, language, sha256, audio }) => {
    if (
      !owner.trim() ||
      !/^[0-9a-f]{64}$/.test(key) ||
      !/^[0-9a-f]{64}$/.test(sha256) ||
      audio.byteLength < 8044 ||
      audio.byteLength > 832044
    )
      throw new ConvexError(400);
    const prior = await ctx.db
      .query("dictations")
      .withIndex("by_owner_key", (q) => q.eq("owner", owner).eq("key", key))
      .unique();
    if (prior) {
      if (prior.language !== language || prior.sha256 !== sha256)
        throw new ConvexError(409);
      return { id: prior._id };
    }
    const clip = await ctx.db.insert("voiceClips", { audio });
    const id = await ctx.db.insert("dictations", {
      owner,
      key,
      language,
      sha256,
      clip,
      status: "queued",
      expires: Date.now() + queueMs,
    });
    return { id };
  },
});

export const dictationStatus = internalQuery({
  args: { id: v.id("dictations"), owner: v.string(), now: v.number() },
  handler: async (ctx, { id, owner, now }) => {
    const row = await ctx.db.get("dictations", id);
    if (!row || row.owner !== owner) throw new ConvexError(404);
    if (row.expires <= now) return { status: "expired" };
    if (row.status === "complete")
      return { status: row.status, transcript: row.transcript };
    return { status: row.status };
  },
});

function encode(buffer: ArrayBuffer) {
  const bytes = new Uint8Array(buffer);
  const pieces = [];
  for (let i = 0; i < bytes.length; i += 8192) {
    pieces.push(String.fromCharCode(...bytes.subarray(i, i + 8192)));
  }
  return btoa(pieces.join(""));
}

// Claim once and delete the audio in the same transaction. Loss of the HTTP
// response or a worker crash cannot trigger another billable transcription.
export const claimDictation = internalMutation({
  args: { lease: v.string() },
  handler: async (ctx, { lease }) => {
    const now = Date.now();
    const row = await ctx.db
      .query("dictations")
      .withIndex("by_queue", (q) => q.eq("status", "queued").gt("expires", now))
      .first();
    if (!row?.clip) return null;
    const clip = await ctx.db.get("voiceClips", row.clip);
    if (!clip) throw new ConvexError(409);
    await ctx.db.delete("voiceClips", row.clip);
    await ctx.db.patch("dictations", row._id, {
      clip: undefined,
      status: "running",
      lease,
      expires: now + processingMs,
    });
    return {
      id: row._id,
      lease,
      language: row.language,
      sha256: row.sha256,
      audio: encode(clip.audio),
    };
  },
});

export const finishDictation = internalMutation({
  args: {
    id: v.id("dictations"),
    lease: v.string(),
    status: v.union(
      v.literal("complete"),
      v.literal("silent"),
      v.literal("failed"),
    ),
    transcript: v.optional(v.string()),
  },
  handler: async (ctx, { id, lease, status, transcript }) => {
    const row = await ctx.db.get("dictations", id);
    if (
      !row ||
      row.status !== "running" ||
      row.lease !== lease ||
      row.expires <= Date.now()
    ) {
      throw new ConvexError(409);
    }
    if (
      status === "complete"
        ? !transcript?.trim() || [...transcript].length > 2000
        : transcript !== undefined
    ) {
      throw new ConvexError(400);
    }
    await ctx.db.patch("dictations", id, {
      status,
      transcript,
      lease: undefined,
      expires: Date.now() + resultMs,
    });
    return true;
  },
});

export const expire = internalMutation({
  args: {},
  handler: async (ctx) => {
    const now = Date.now();
    const rows = await ctx.db
      .query("dictations")
      .withIndex("by_expiry", (q) => q.lte("expires", now))
      .take(128);
    // Leave headroom under the 16 MiB transaction limit even if every
    // abandoned question holds a maximum-duration clip.
    let remainingClips = 12;
    for (const row of rows) {
      if (row.clip) {
        if (!remainingClips) continue;
        await ctx.db.delete("voiceClips", row.clip);
        remainingClips--;
      }
      if (row.status === "expired") {
        await ctx.db.delete("dictations", row._id);
      } else {
        // Retain the digest for deduplication only. Never put a lost claim back in the queue.
        await ctx.db.patch("dictations", row._id, {
          status: "expired",
          clip: undefined,
          transcript: undefined,
          lease: undefined,
          expires: now + duplicateWindowMs,
        });
      }
    }
  },
});
