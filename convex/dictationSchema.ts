import { defineTable } from "convex/server";
import { v } from "convex/values";

export const languageCode = v.union(
  v.literal("en-IN"),
  v.literal("hi-IN"),
  v.literal("bn-IN"),
  v.literal("mr-IN"),
  v.literal("ta-IN"),
  v.literal("te-IN"),
  v.literal("gu-IN"),
  v.literal("kn-IN"),
  v.literal("ml-IN"),
  v.literal("pa-IN"),
  v.literal("od-IN"),
);

export const dictationTables = {
  // Created and bound atomically. Polling a status never reads the microphone bytes.
  voiceClips: defineTable({ audio: v.bytes() }),
  dictations: defineTable({
    owner: v.string(),
    key: v.string(),
    sha256: v.string(),
    language: languageCode,
    status: v.union(
      v.literal("queued"),
      v.literal("running"),
      v.literal("complete"),
      v.literal("silent"),
      v.literal("failed"),
      v.literal("expired"),
    ),
    clip: v.optional(v.id("voiceClips")),
    lease: v.optional(v.string()),
    transcript: v.optional(v.string()),
    expires: v.number(),
  })
    .index("by_owner_key", ["owner", "key"])
    .index("by_queue", ["status", "expires"])
    .index("by_expiry", ["expires"]),
};
