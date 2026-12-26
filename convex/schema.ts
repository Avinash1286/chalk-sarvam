import { defineSchema, defineTable } from "convex/server";
import { v } from "convex/values";
import { dictationTables, languageCode } from "./dictationSchema";
import { sessionTables } from "./sessionSchema";
import { storageTables } from "./storageSchema";

export const kind = v.union(v.literal("render"), v.literal("generate"));
export const failure = v.union(
  v.literal("source_invalid"),
  v.literal("render_failed"),
  v.literal("generation_failed"),
  v.literal("storage_failed"),
);
export const fileRef = v.object({
  storageId: v.id("_storage"),
  sha256: v.string(),
  size: v.number(),
});
export const options = {
  language: v.optional(languageCode), // English lessons saved before language selection
  seconds: v.union(
    v.literal(30),
    v.literal(60),
    v.literal(90),
    v.literal(120),
    v.literal(180),
    v.literal(240),
    v.literal(300),
  ),
  pace: v.union(v.literal("slow"), v.literal("normal"), v.literal("brisk")),
  quality: v.union(v.literal("medium"), v.literal("high")),
  voice: v.string(),
};
export const details = v.object({ topic: v.string(), ...options });

export default defineSchema({
  ...dictationTables,
  ...sessionTables,
  ...storageTables,
  resumes: defineTable({
    owner: v.string(),
    key: v.string(),
    job: v.id("jobs"),
  }).index("by_owner_key", ["owner", "key"]),
  preferences: defineTable({
    owner: v.string(),
    revision: v.number(),
    ...options,
  }).index("by_owner", ["owner"]),
  jobs: defineTable({
    owner: v.string(),
    key: v.string(),
    kind,
    status: v.union(
      v.literal("queued"),
      v.literal("running"),
      v.literal("complete"),
      v.literal("failed"),
      v.literal("cancelled"),
    ),
    ready: v.boolean(),
    due: v.optional(v.number()),
    attempt: v.number(),
    worker: v.optional(v.string()),
    lease: v.optional(v.string()),
    expires: v.optional(v.number()),
    segments: v.array(v.number()),
    totalSeconds: v.optional(v.number()),
    details: v.optional(details),
    title: v.optional(v.string()),
    checkpoint: v.optional(v.boolean()),
    hasPoster: v.optional(v.boolean()),
    sceneEnds: v.optional(v.array(v.number())),
    error: v.optional(failure),
    createdAt: v.number(),
    updatedAt: v.number(),
  })
    .index("by_owner", ["owner"])
    .index("by_owner_key", ["owner", "key"])
    .index("by_ready", ["ready"])
    .index("by_expiry", ["status", "expires"])
    .index("by_due", ["status", "ready", "due"]),
  files: defineTable({
    job: v.id("jobs"),
    // -4 is a verified render bundle for generation recovery. -3 is the poster, -2 is private input, -1 is the final movie, nonnegative values are HLS.
    index: v.number(),
    data: fileRef,
  })
    .index("by_job_index", ["job", "index"])
    .index("by_storage", ["data.storageId"]),
});
