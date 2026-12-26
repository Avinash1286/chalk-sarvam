import { httpRouter } from "convex/server";
import type { FunctionReference } from "convex/server";
import { ConvexError } from "convex/values";
import { internal } from "./_generated/api";
import { httpAction } from "./_generated/server";

const http = httpRouter();
type Role = "gateway" | "worker" | "either";
type Target =
  | { query: FunctionReference<"query", "internal"> }
  | { mutation: FunctionReference<"mutation", "internal"> };

function matches(token: string, secret: string) {
  let different = token.length ^ secret.length;
  for (let i = 0; i < secret.length; ++i) {
    different |= token.charCodeAt(i) ^ secret.charCodeAt(i);
  }
  return different === 0;
}

function reply(status: number, result: unknown) {
  return new Response(JSON.stringify(result), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "private, no-store" },
  });
}

function route(name: string, role: Role, target: Target) {
  http.route({
    path: `/internal/${name}`,
    method: "POST",
    handler: httpAction(async (ctx, request): Promise<Response> => {
      const gateway = process.env.CHALK_GATEWAY_SECRET;
      const worker = process.env.CHALK_WORKER_SECRET;
      if (!gateway || !worker || gateway.length < 32 || worker.length < 32 || gateway === worker) {
        return reply(503, { error: "not_configured" });
      }
      const token = request.headers.get("authorization")?.match(/^Bearer (\S+)$/i)?.[1] ?? "";
      const isGateway = matches(token, gateway);
      const isWorker = matches(token, worker);
      if (!isGateway && !isWorker) return reply(401, { error: "unauthorized" });
      if ((role === "gateway" && !isGateway) || (role === "worker" && !isWorker)) {
        return reply(403, { error: "forbidden" });
      }
      // All media, including the input bundle, travels via direct storage URLs.
      if (Number(request.headers.get("content-length")) > 16384) {
        return reply(413, { error: "too_large" });
      }
      let args: Record<string, unknown>;
      try {
        const text = await request.text();
        if (text.length > 16384) return reply(413, { error: "too_large" });
        args = JSON.parse(text);
        if (!args || typeof args !== "object" || Array.isArray(args)) throw new Error();
      } catch {
        return reply(400, { error: "invalid_request" });
      }
      if (name === "claim") args.lease = crypto.randomUUID();
      // Request time comes from this action. Cached reads must never extend a session.
      if (name === "session") args.now = Date.now();
      try {
        const result =
          "query" in target
            ? await ctx.runQuery(target.query, args)
            : await ctx.runMutation(target.mutation, args);
        return reply(200, result);
      } catch (error) {
        if (error instanceof ConvexError) {
          if (error.data === 404) return reply(404, { error: "not_found" });
          if (error.data === 409) return reply(409, { error: "conflict" });
          if (error.data === 400) return reply(400, { error: "invalid_request" });
        }
        if (error instanceof Error && error.message.includes("ArgumentValidationError")) {
          return reply(400, { error: "invalid_request" });
        }
        return reply(500, { error: "internal_error" });
      }
    }),
  });
}

route("upload", "either", { mutation: internal.storage.upload });
route("issueSession", "gateway", { mutation: internal.sessions.issueSession });
route("consumeSession", "gateway", { mutation: internal.sessions.consumeSession });
route("revokeSessions", "gateway", { mutation: internal.sessions.revokeSessions });
route("session", "gateway", { query: internal.sessions.session });
route("create", "gateway", { mutation: internal.jobs.create });
route("status", "gateway", { query: internal.jobs.status });
route("library", "gateway", { query: internal.jobs.library });
route("preferences", "gateway", { query: internal.jobs.preferences });
route("savePreferences", "gateway", { mutation: internal.jobs.savePreferences });
route("file", "gateway", { query: internal.jobs.file });
route("cancel", "gateway", { mutation: internal.jobs.cancel });
route("resume", "gateway", { mutation: internal.jobs.resume });
route("claim", "worker", { mutation: internal.jobs.claim });
route("retention", "worker", { query: internal.jobs.retention });
route("restore", "worker", { mutation: internal.jobs.restore });
route("heartbeat", "worker", { mutation: internal.jobs.heartbeat });
route("start", "worker", { mutation: internal.jobs.start });
route("segment", "worker", { mutation: internal.jobs.segment });
route("finish", "worker", { mutation: internal.jobs.finish });
route("fail", "worker", { mutation: internal.jobs.fail });

export default http;
