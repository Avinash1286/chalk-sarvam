import { legacyModel, type Model } from "./models";
import type { Study } from "./study";
import type { Notes } from "./Notes";
import type { Cue } from "./live/moment";

export function readCue(id: string, atMs: number, signal: AbortSignal) {
  return fetchStudio<Cue>(
    "jobs/" + encodeURIComponent(id) + "/context?atMs=" + atMs,
    {
      method: "GET",
      signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
    },
  );
}

export type Preferences = {
  revision: number;
  model?: string;
  seconds: number;
  language: string;
  voice: string;
  quality: "high" | "medium";
  pace: "slow" | "normal" | "brisk";
};
export type Create = Omit<Preferences, "revision" | "model"> & {
  topic: string;
  model: string;
  study?: Study;
};
export type Config = {
  generation_enabled: boolean;
  models: Model[];
  default_model: string;
  tutor_enabled: boolean;
  languages: {
    code: string;
    name: string;
    native_name: string;
    default_voice: string;
  }[];
  voices: { id: string; name: string; language: string }[];
  qualities: Preferences["quality"][];
  paces: Preferences["pace"][];
  durations: number[];
};
type Session = {
  config: Config;
  settings: Preferences;
  user: { id: string; display_name: string };
};
export type JobRecord = {
  id: string;
  title: string | null;
  kind: "render" | "generate";
  attempt: number;
  status: "queued" | "running" | "complete" | "failed" | "cancelled";
  error:
    | "source_invalid"
    | "render_failed"
    | "storage_failed"
    | "plan_invalid"
    | "generation_failed"
    | null;
  segments: number[];
  sceneEnds: number[];
  provisional?: boolean;
  streamPlayable?: boolean;
  sourceIds?: string[][];
  hasPoster: boolean;
  canResume: boolean;
  assetsReady: boolean;
  details:
    | (Omit<Create, "language" | "model"> & {
        language?: string;
        model?: string;
      })
    | null;
  totalSeconds: number | null;
  createdAt: number;
  updatedAt: number;
};
const reasons = {
  source_invalid: "The lesson files are incomplete or damaged.",
  render_failed: "The animation could not be completed.",
  storage_failed: "The lesson could not be saved.",
  plan_invalid:
    "The lesson plan failed validation before any scenes were created. For a chapter, open Learning paths and choose Retry chapter if available. For a standalone lesson, send a new request.",
  generation_failed:
    "Generation stopped. Check the provider receipts before submitting again.",
};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function mediaPath(id: string, stream: boolean) {
  if (!/^[a-zA-Z0-9_-]+$/.test(id)) throw new Error("Invalid lesson ID.");
  return "/v1/jobs/" + id + (stream ? "/index.m3u8" : "/lesson.mp4");
}

export function asVideo(row: JobRecord) {
  if (row.status === "cancelled") throw new ApiError(404, "Lesson deleted.");
  const published = row.segments.reduce((sum, n) => sum + n, 0);
  const status =
    row.status === "complete"
      ? "ready"
      : row.status === "running"
        ? "generating"
        : row.status;
  const ends = row.sceneEnds;
  // A live cut is known as soon as its first fragment is committed. It is
  // neither a promise that the scene is buffered nor the whole lesson count.
  const planned = row.details
    ? Math.min(14, Math.ceil(row.details.seconds / 20))
    : 0;
  return {
    id: row.id,
    title: row.title || "",
    topic: row.details?.topic || row.title || "Saved lesson",
    status: status as "ready" | "queued" | "generating" | "failed",
    attempt: row.attempt,
    language: row.details?.language ?? "en-IN",
    voice: row.details?.voice,
    model: row.details ? (row.details.model ?? legacyModel) : undefined,
    study: row.details?.study,
    sourceIds: row.sourceIds,
    sceneEnds: ends,
    revision: row.updatedAt,
    created_at: new Date(row.createdAt).toISOString(),
    preview_url: published ? mediaPath(row.id, true) : null,
    // Start fetching the EVENT immediately, but let the renderer decide
    // when its remaining boards can keep up with the viewer.
    incremental: row.streamPlayable !== undefined,
    preview_ready_to_play:
      status === "ready" || (published > 0 && row.streamPlayable !== false),
    assets_ready: row.assetsReady,
    download_url: status === "ready" ? mediaPath(row.id, false) : null,
    scene_count: row.provisional
      ? Math.max(planned, ends.length)
      : ends.length || planned,
    preview_scene_count: ends.filter((end) => end <= published + 1e-6).length,
    poster: row.hasPoster
      ? "/v1/jobs/" + encodeURIComponent(row.id) + "/poster.jpg"
      : undefined,
    published_seconds: published,
    total_seconds: row.totalSeconds,
    target_duration_seconds: row.details?.seconds,
    failure: row.error
      ? {
          reason: reasons[row.error],
          resumable: row.canResume,
        }
      : null,
  };
}
export type VideoJob = ReturnType<typeof asVideo>;
export const mediaUrl = (job: VideoJob, stream = false) =>
  mediaPath(job.id, stream);
export const fileUrl = (job: VideoJob) => mediaUrl(job);

async function fetchStudio<T>(path: string, init: RequestInit): Promise<T> {
  const res = await fetch("/v1/" + path, {
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    signal: AbortSignal.timeout(30000),
    ...init,
    headers: {
      ...(init.method === "GET" ? {} : { "X-Chalk-Request": "studio-v1" }),
      ...init.headers,
    },
  });
  if (res.status === 204) return undefined as T;
  if (!res.ok) {
    if (res.status === 401 && path !== "session") expire();
    const detail = (await res.json().catch(() => null))?.detail;
    const message =
      path === "settings" && res.status === 409
        ? "Your settings changed elsewhere. Reload the saved settings."
        : typeof detail === "string"
          ? detail
          : res.status === 422
            ? "Check the information you entered."
            : "Studio is unavailable.";
    throw new ApiError(res.status, message);
  }
  return res.json();
}

export function request<T>(
  path: string,
  method = "GET",
  body?: unknown,
  key?: string,
): Promise<T> {
  return fetchStudio<T>(path, {
    method,
    headers: {
      ...(body ? { "Content-Type": "application/json" } : {}),
      ...(key ? { "Idempotency-Key": key } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
}

// Only read the state of accepted work. A transport failure here says nothing
// about whether the worker finished, and must never replay a submission.
export function transientRead(error: unknown) {
  return (
    error instanceof TypeError ||
    (error instanceof DOMException && error.name === "TimeoutError") ||
    (error instanceof ApiError &&
      (error.status === 408 || error.status === 429 || error.status >= 500))
  );
}

export function watchProgress(
  initialDelay: number,
  check: (
    read: <T>(path: string) => Promise<T>,
    signal: AbortSignal,
  ) => Promise<number | void>,
  failure: () => void,
) {
  const controller = new AbortController();
  const { signal } = controller;
  let retryDelay = 1000;
  let timer = window.setTimeout(poll, initialDelay);
  function read<T>(path: string) {
    return fetchStudio<T>(path, {
      method: "GET",
      signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
    });
  }
  async function poll() {
    if (signal.aborted) return;
    try {
      const delay = await check(read, signal);
      retryDelay = 1000;
      if (!signal.aborted && delay !== undefined)
        timer = window.setTimeout(poll, delay);
    } catch (error) {
      if (signal.aborted) return;
      if (!transientRead(error)) return failure();
      timer = window.setTimeout(poll, retryDelay);
      retryDelay = Math.min(retryDelay * 2, 8000);
    }
  }
  return () => {
    controller.abort();
    window.clearTimeout(timer);
  };
}

export function uploadNotes(file: File) {
  return fetchStudio<Notes>("documents", {
    method: "POST",
    headers: {
      "Content-Type": "application/pdf",
      "X-Document-Title": encodeURIComponent(file.name),
    },
    body: file,
    signal: AbortSignal.timeout(120000),
  });
}

export function transcribe(audio: Blob, language: string, signal: AbortSignal) {
  return fetchStudio<{ transcript: string }>("dictation", {
    method: "POST",
    headers: {
      "Content-Type": "audio/wav",
      "X-Chalk-Language": language,
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: audio,
    signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
  });
}

export async function library() {
  const rows = new Map<string, VideoJob>();
  let cursor: string | null = null;
  do {
    const page: { items: JobRecord[]; cursor: string | null } = await request(
      "jobs" + (cursor ? "?cursor=" + encodeURIComponent(cursor) : ""),
    );
    for (const row of page.items) rows.set(row.id, asVideo(row));
    cursor = page.cursor;
  } while (cursor);
  return rows;
}
export async function detail(id: string) {
  return asVideo(await request<JobRecord>("jobs/" + encodeURIComponent(id)));
}
export function submit(body: Create, key: string, resume?: string) {
  return request<{ id: string }>(
    resume ? "jobs/" + encodeURIComponent(resume) + "/resume" : "jobs/generate",
    "POST",
    resume ? undefined : body,
    key,
  );
}

const sessions = new BroadcastChannel("chalk-session");
function expire() {
  document.querySelectorAll("video").forEach((video) => video.pause());
  window.dispatchEvent(new Event("chalk-expired"));
}
function clearLocal() {
  for (const key of Object.keys(sessionStorage)) {
    if (key.startsWith("chalk:")) sessionStorage.removeItem(key);
  }
}
sessions.onmessage = () => {
  expire();
  clearLocal();
  location.reload();
};
export type AuthMode = "local" | "cognito";
export const bootstrap = () => request<Session>("session");

export async function restoreSession() {
  // Consume the callback once, before another tab can trigger a reload.
  // A URL flag is never proof that a session was established.
  const url = new URL(location.href);
  const outcome = url.searchParams.get("signin");
  if (outcome !== null) {
    url.searchParams.delete("signin");
    history.replaceState(history.state, "", url);
  }
  const [{ mode }, session] = await Promise.all([
    request<{ mode: AuthMode }>("auth/config"),
    bootstrap().catch((error) => {
      if (error instanceof ApiError && error.status === 401) return undefined;
      throw error;
    }),
  ]);
  if (mode !== "local" && mode !== "cognito")
    throw new Error("Unknown sign-in method.");
  let message = "";
  if (mode === "cognito") {
    if (outcome === "success" && session) sessions.postMessage("signed-in");
    else if (outcome === "denied")
      message = "This account doesn’t have access. Try an invited account.";
    else if (outcome === "failed" || outcome === "success")
      message = "We couldn’t finish signing you in. Please try again.";
  }
  return { mode, session, message };
}

export async function login(username: string, password: string) {
  await request("session", "POST", { username, password });
  sessions.postMessage("signed-in");
  return bootstrap();
}
export async function logout(mode: AuthMode) {
  await request("session", "DELETE");
  clearLocal();
  expire();
  sessions.postMessage("signed-out");
  if (mode === "cognito") location.replace("/v1/auth/logout");
}
