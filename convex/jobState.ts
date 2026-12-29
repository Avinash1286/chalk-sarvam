import type { Doc } from "./_generated/dataModel";

export function canResume(job: Doc<"jobs">) {
  return (
    job.status === "failed" &&
    job.error !== "source_invalid" &&
    (job.kind === "render" || !!job.checkpoint)
  );
}

// A planning rejection must precede even the opening of a provisional stream.
export function beforeMedia(job: Doc<"jobs">) {
  return (
    job.kind === "generate" &&
    job.attempt === 1 &&
    !job.checkpoint &&
    job.totalSeconds === undefined &&
    job.title === undefined &&
    !job.streamClock &&
    !job.sceneEnds &&
    !job.segments.length
  );
}
