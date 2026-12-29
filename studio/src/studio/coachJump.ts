import type { VideoJob } from "./api";

export type Jump = { job: string; atMs: number; mode?: "ask" | "teach" };

export function reviewTarget(
  jump: Jump | null,
  job: Pick<VideoJob, "id" | "status" | "published_seconds" | "sceneEnds">,
  tutorEnabled: boolean,
) {
  if (
    !tutorEnabled ||
    !jump?.mode ||
    jump.job !== job.id ||
    job.status !== "ready" ||
    (jump.mode === "teach" && !job.sceneEnds.length) ||
    !Number.isSafeInteger(jump.atMs) ||
    jump.atMs < 0 ||
    jump.atMs >= Math.floor(job.published_seconds * 1000)
  )
    return null;
  return { atMs: jump.atMs, mode: jump.mode };
}

// A seek can report the requested time while the previous drawing is still visible.
export function frameAt(
  video: Pick<
    HTMLVideoElement,
    "paused" | "seeking" | "currentTime" | "readyState" | "HAVE_CURRENT_DATA"
  >,
  atMs: number,
) {
  return (
    video.paused &&
    !video.seeking &&
    video.readyState >= video.HAVE_CURRENT_DATA &&
    Math.abs(video.currentTime * 1000 - atMs) < 0.5
  );
}
