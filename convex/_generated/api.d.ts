/* eslint-disable */
/**
 * Generated `api` utility.
 *
 * THIS CODE IS AUTOMATICALLY GENERATED.
 *
 * To regenerate, run `npx convex dev`.
 * @module
 */

import type * as briefing from "../briefing.js";
import type * as coach from "../coach.js";
import type * as crons from "../crons.js";
import type * as dictation from "../dictation.js";
import type * as dictationSchema from "../dictationSchema.js";
import type * as documents from "../documents.js";
import type * as http from "../http.js";
import type * as jobState from "../jobState.js";
import type * as jobs from "../jobs.js";
import type * as learning from "../learning.js";
import type * as paths from "../paths.js";
import type * as revision from "../revision.js";
import type * as sessionSchema from "../sessionSchema.js";
import type * as sessions from "../sessions.js";
import type * as storage from "../storage.js";
import type * as storageSchema from "../storageSchema.js";

import type {
  ApiFromModules,
  FilterApi,
  FunctionReference,
} from "convex/server";

declare const fullApi: ApiFromModules<{
  briefing: typeof briefing;
  coach: typeof coach;
  crons: typeof crons;
  dictation: typeof dictation;
  dictationSchema: typeof dictationSchema;
  documents: typeof documents;
  http: typeof http;
  jobState: typeof jobState;
  jobs: typeof jobs;
  learning: typeof learning;
  paths: typeof paths;
  revision: typeof revision;
  sessionSchema: typeof sessionSchema;
  sessions: typeof sessions;
  storage: typeof storage;
  storageSchema: typeof storageSchema;
}>;

/**
 * A utility for referencing Convex functions in your app's public API.
 *
 * Usage:
 * ```js
 * const myFunctionReference = api.myModule.myFunction;
 * ```
 */
export declare const api: FilterApi<
  typeof fullApi,
  FunctionReference<any, "public">
>;

/**
 * A utility for referencing Convex functions in your app's internal API.
 *
 * Usage:
 * ```js
 * const myFunctionReference = internal.myModule.myFunction;
 * ```
 */
export declare const internal: FilterApi<
  typeof fullApi,
  FunctionReference<any, "internal">
>;

export declare const components: {};
