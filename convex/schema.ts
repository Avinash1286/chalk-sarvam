import { defineSchema, defineTable } from "convex/server";
import { v } from "convex/values";
import { dictationTables, languageCode } from "./dictationSchema";
import { sessionTables } from "./sessionSchema";
import { storageTables } from "./storageSchema";

export const kind = v.union(v.literal("render"), v.literal("generate"));
export const failure = v.union(
  v.literal("source_invalid"),
  v.literal("plan_invalid"),
  v.literal("render_failed"),
  v.literal("generation_failed"),
  v.literal("storage_failed"),
);
export const fileRef = v.object({
  storageId: v.id("_storage"),
  sha256: v.string(),
  size: v.number(),
});
const mediaOptions = {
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
const study = v.object({
  document: v.string(),
  mode: v.union(v.literal("overview"), v.literal("teach"), v.literal("revision"), v.literal("deep")),
  concepts: v.array(v.string()),
  first: v.optional(v.number()),
  last: v.optional(v.number()),
});
const lessonModel = v.union(
  v.literal("sarvam-105b"),
  v.literal("sarvam-105b-conversations"),
  v.literal("glm5.3"),
  v.literal("glm5.3-flash"),
  v.literal("gemma4"),
  v.literal("deepseekv4.1-flash-1017"),
  v.literal("deepseekv4.1-flash-1017-interactive"),
  v.literal("deepseekv4.1-flash-1214"),
  v.literal("qwen38-27b"),
  // Cerebras IDs stay distinct from Sarvam's, including the two Qwen routes.
  v.literal("inkling-2-small"),
  v.literal("qwen-3.8-27b"),
  v.literal("gpt-oss-120b"),
);
export const options = { ...mediaOptions, model: v.optional(lessonModel) };
export const details = v.object({
  topic: v.string(),
  ...options,
  study: v.optional(study),
});
export const pathRequest = {
  goal: v.string(),
  level: v.union(v.literal("beginner"), v.literal("intermediate"), v.literal("advanced")),
  language: languageCode,
};
const check = {
  question: v.string(),
  choices: v.array(v.string()),
  answer: v.number(),
  explanation: v.string(),
};
const savedCheck = v.optional(v.object({ ...check, choice: v.optional(v.number()) }));
const chapterBase = { title: v.string(), objective: v.string() };
export const chapterContent = {
  ...chapterBase,
  diagnostic: v.optional(v.object(check)),
  practice: v.optional(v.object(check)),
};
export const chapterRef = v.object({ id: v.string(), index: v.number() });
export const pathReceipt = v.object({
  status: v.union(v.literal("complete"), v.literal("unknown"), v.literal("rejected")),
  request_sha256: v.string(),
  response_sha256: v.optional(v.string()),
  prompt_tokens: v.optional(v.number()),
  completion_tokens: v.optional(v.number()),
  total_tokens: v.optional(v.number()),
  elapsed_ms: v.number(),
  http_status: v.optional(v.number()),
});
// One group of concept identifiers per scene. The PDF and evidence stay in document storage.
export const sourceIds = v.optional(v.array(v.array(v.string())));

// A segment owns only maps for scenes that begin inside that segment.
// Keep prompts, images and storage handles out of this projection.
export const cueMaps = v.optional(v.array(v.object({
  scene: v.number(),
  language: languageCode,
  startMs: v.number(),
  endMs: v.optional(v.number()),
  cues: v.array(v.object({
    startMs: v.number(),
    endMs: v.number(),
    words: v.array(v.object({ atMs: v.number(), text: v.string() })),
  })),
  regions: v.array(v.object({
    id: v.string(),
    atMs: v.number(),
    kind: v.union(v.literal("text"), v.literal("graphic")),
    box: v.array(v.number()),
    text: v.optional(v.string()),
    title: v.optional(v.boolean()),
    cue: v.optional(v.number()),
  })),
})));

export const activity = v.union(
  v.literal("scene"), v.literal("doubt"), v.literal("practice"), v.literal("teachback"),
  v.literal("identify"), v.literal("match"), v.literal("sequence"), v.literal("predict"),
);
export const grade = v.union(v.literal("again"), v.literal("known"));

export default defineSchema({
  dailyBriefings: defineTable({
    owner: v.string(),
    minute: v.number(),
    timezone: v.string(),
    slots: v.array(v.number()),
    scheduled: v.id("_scheduled_functions"),
    preparedAt: v.optional(v.number()),
    cards: v.array(v.id("revisionCards")),
  }).index("by_owner", ["owner"]),
  learningGoals: defineTable({
    owner: v.string(),
    goal: v.string(),
    dailyMinutes: v.number(),
    deadline: v.optional(v.string()),
    timezone: v.optional(v.string()),
  }).index("by_owner", ["owner"]),
  coachSessions: defineTable({
    owner: v.string(), session: v.optional(v.string()), temporary: v.optional(v.string()), epoch: v.number(),
    key: v.optional(v.string()), busyUntil: v.optional(v.number()),
    history: v.array(v.object({ role: v.string(), text: v.string() })),
  }).index("by_owner", ["owner"]),
  coachUsage: defineTable({
    owner: v.string(), key: v.string(), digest: v.string(), reset: v.boolean(),
    at: v.number(), state: v.string(), input: v.optional(v.number()), output: v.optional(v.number()),
  }).index("by_key", ["owner", "key"]),
  // Keep only the idempotency binding after a learner removes a path.
  pathKeys: defineTable({
    owner: v.string(),
    key: v.string(),
    path: v.id("paths"),
  }).index("by_owner_key", ["owner", "key"]),
  paths: defineTable({
    owner: v.string(),
    ...pathRequest,
    status: v.union(
      v.literal("queued"), v.literal("running"), v.literal("ready"), v.literal("failed"),
    ),
    title: v.optional(v.string()),
    chapters: v.array(v.object({
      ...chapterBase,
      diagnostic: savedCheck,
      practice: savedCheck,
      jobId: v.union(v.id("jobs"), v.null()),
      completed: v.boolean(),
    })),
    createdAt: v.number(),
    updatedAt: v.number(),
    lease: v.optional(v.string()),
    expires: v.optional(v.number()),
    receipt: v.optional(pathReceipt),
  })
    .index("by_owner", ["owner"])
    .index("by_queue", ["status", "expires"]),
  // References only. Questions, notes and transcript text never enter a review record.
  revisionCards: defineTable({
    owner: v.string(),
    job: v.id("jobs"),
    document: v.optional(v.id("documents")),
    kind: activity,
    ref: v.string(),
    scene: v.number(),
    atMs: v.number(),
    attempts: v.number(),
    known: v.number(),
    step: v.number(),
    due: v.number(),
    updatedAt: v.number(),
    recent: v.array(v.object({
      key: v.string(), time: v.number(), grade, review: v.boolean(),
    })),
  })
    .index("by_owner", ["owner"])
    .index("by_owner_due", ["owner", "due"])
    .index("by_source", ["job", "kind", "ref"])
    .index("by_document", ["document"]),
  tutorRequests: defineTable({
    digest: v.string(),
    started: v.number(),
    outcome: v.optional(v.union(v.literal("complete"), v.literal("interrupted"))),
    inputTokens: v.optional(v.number()),
    outputTokens: v.optional(v.number()),
  }).index("by_digest", ["digest"]),
  ...dictationTables,
  ...sessionTables,
  ...storageTables,
  documents: defineTable({
    owner: v.string(),
    title: v.string(),
    pages: v.number(),
    digest: v.string(),
    // Omitted on idle documents, including notes uploaded before analysis was introduced.
    status: v.optional(v.union(
      v.literal("queued"), v.literal("running"), v.literal("ready"), v.literal("failed"),
    )),
    language: v.optional(v.string()),
    lease: v.optional(v.string()),
    expires: v.optional(v.number()),
  })
    .index("by_status_expiry", ["status", "expires"])
    .index("by_owner", ["owner"])
    .index("by_owner_digest", ["owner", "digest"]),
  documentFiles: defineTable({
    document: v.id("documents"),
    kind: v.union(v.literal("pdf"), v.literal("parsed"), v.literal("analysis")),
    data: fileRef,
  })
    .index("by_document_kind", ["document", "kind"])
    .index("by_storage", ["data.storageId"]),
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
    // Absent on legacy streams encoded against a complete, fixed clock.
    streamClock: v.optional(v.union(v.literal("provisional"), v.literal("exact"))),
    streamPlayable: v.optional(v.boolean()),
    details: v.optional(details),
    chapter: v.optional(chapterRef),
    supersededBy: v.optional(v.id("jobs")),
    leaseExpired: v.optional(v.literal(true)),
    title: v.optional(v.string()),
    checkpoint: v.optional(v.boolean()),
    hasPoster: v.optional(v.boolean()),
    sceneEnds: v.optional(v.array(v.number())),
    sourceIds,
    error: v.optional(failure),
    createdAt: v.number(),
    updatedAt: v.number(),
  })
    .index("by_owner", ["owner"])
    .index("by_owner_key", ["owner", "key"])
    .index("by_owner_status", ["owner", "status"])
    .index("by_ready", ["ready"])
    .index("by_expiry", ["status", "expires"])
    .index("by_due", ["status", "ready", "due"]),
  files: defineTable({
    job: v.id("jobs"),
    // -4 is a verified render bundle for generation recovery. -3 is the poster, -2 is private input, -1 is the final movie, nonnegative values are HLS.
    index: v.number(),
    data: fileRef,
    cueMaps,
  })
    .index("by_job_index", ["job", "index"])
    .index("by_storage", ["data.storageId"]),
});
