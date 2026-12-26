import { defineTable } from "convex/server";
import { v } from "convex/values";

export const lessonAccess = v.union(v.literal("ticket"), v.literal("viewer"));
export const sessionKind = v.union(v.literal("studio"), v.literal("login"), lessonAccess);

// Only SHA-256 digests of random credentials reach the database. A pending
// hosted login has no identity until the gateway verifies the callback.
export const sessionTables = {
  sessions: defineTable({
    digest: v.string(),
    expires: v.number(),
    scope: v.union(
      v.object({ kind: v.literal("login") }),
      v.object({ kind: v.literal("studio"), owner: v.string(), name: v.string() }),
      v.object({ kind: lessonAccess, owner: v.string(), job: v.id("jobs") }),
    ),
  })
    .index("by_digest", ["digest"])
    .index("by_expiry", ["expires"]),
};
