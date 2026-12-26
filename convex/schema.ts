import { defineSchema, defineTable } from "convex/server";
import { v } from "convex/values";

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

export default defineSchema({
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
    error: v.optional(failure),
    createdAt: v.number(),
    updatedAt: v.number(),
  })
    .index("by_owner_key", ["owner", "key"])
    .index("by_ready", ["ready"])
    .index("by_expiry", ["status", "expires"])
    .index("by_due", ["status", "ready", "due"]),
  files: defineTable({
    job: v.id("jobs"),
    // -2 is private input, -1 is the final movie, nonnegative values are HLS.
    index: v.number(),
    data: fileRef,
  })
    .index("by_job_index", ["job", "index"])
    .index("by_storage", ["data.storageId"]),
});
