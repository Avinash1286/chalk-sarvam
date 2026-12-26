import type { VideoJob } from "./api";

export const isActive = (job: VideoJob) =>
  job.status === "queued" || job.status === "generating";
export const statusLabel = (job: VideoJob) =>
  job.status === "ready"
    ? "Completed"
    : job.status === "failed"
      ? "Stopped"
      : job.status === "queued"
        ? "Queued"
        : "Generating";
