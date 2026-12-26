import { defineTable } from "convex/server";
import { v } from "convex/values";

export const storageTables = {
  // A single checkpoint. Keep both endpoints fixed until the cursor finishes.
  storageScan: defineTable({
    from: v.number(),
    before: v.number(),
    cursor: v.union(v.string(), v.null()),
  }),
};
