import type { VideoJob } from "./api";

export const detailInterval = 500;

export function nextDetailDelay(
  delay: number,
  elapsed: number,
  awaitingOpening: boolean,
) {
  // While waiting for the opener, count successful request time toward the
  // interval. Requests stay serial and errors still get the full backoff.
  return awaitingOpening && delay === detailInterval
    ? Math.max(0, delay - elapsed)
    : delay;
}

export function applyDetail(jobs: VideoJob[], job: VideoJob): VideoJob[] {
  const index = jobs.findIndex((item) => item.id === job.id);
  const previous = jobs[index];
  // Avoid reviving a deleted item or rewinding a newer library response.
  if (!previous || previous.revision > job.revision) return jobs;
  if (previous.revision === job.revision) {
    // Convex can commit two transitions within the same millisecond.
    if (previous.status === "ready" || previous.status === "failed")
      return jobs;
    if (previous.published_seconds > job.published_seconds) return jobs;
    if (previous.attempt > job.attempt) return jobs;
    if (
      previous.attempt === job.attempt &&
      previous.status === job.status &&
      previous.preview_ready_to_play &&
      !job.preview_ready_to_play
    )
      return jobs;
    // The checkpoint can become durable in the same millisecond as a segment.
    // A late provisional response may not revoke that clock or its source map.
    if (previous.assets_ready && !job.assets_ready) return jobs;
    if (
      previous.status === job.status &&
      previous.attempt === job.attempt &&
      previous.preview_ready_to_play === job.preview_ready_to_play &&
      previous.assets_ready === job.assets_ready &&
      previous.published_seconds === job.published_seconds
    )
      return jobs;
  }
  return jobs.with(index, job);
}

export interface SubmittedPlayback {
  key: string;
  video: HTMLVideoElement;
  claim: () => boolean;
}

export function preparePlayback(key: string): SubmittedPlayback {
  // Some browsers grant audible playback per element. Use the Generate gesture on the
  // very element that will receive this job's stream. No source is loaded at submission.
  const video = document.createElement("video");
  video.crossOrigin = "use-credentials";
  video.playsInline = true;
  void video.play().catch(() => {});
  video.pause();
  let pending = true;
  return {
    key,
    video,
    claim() {
      const allowed = pending;
      pending = false;
      return allowed;
    },
  };
}

export interface FirstBatch {
  time: number;
  seconds: number;
  attempt: number;
  retained: boolean;
  previous?: { seconds: number; time: number };
  latest?: { seconds: number; time: number };
}

export function observePublication(
  first: FirstBatch | null,
  job: VideoJob,
  now = performance.now(),
): FirstBatch {
  const { attempt, published_seconds: seconds } = job;
  // A new worker must verify the retained prefix before publishing. Its
  // cold-start time says nothing about the rate of subsequent encoding.
  if (!first || first.attempt !== attempt || job.status === "queued") {
    return {
      attempt,
      seconds,
      time: now,
      retained: attempt > 1 || job.status === "queued",
    };
  }
  if (first.retained && seconds > first.seconds) {
    return { attempt, seconds, time: now, retained: false };
  }
  // Record when Studio actually observed new segments. A later HLS playlist
  // refresh must not be mistaken for slower encoding.
  if (attempt === 1 && seconds > (first.latest?.seconds ?? first.seconds)) {
    return { ...first, previous: first.latest, latest: { seconds, time: now } };
  }
  return first;
}

const segmentSeconds = 3;
const fastLead = 2 * segmentSeconds;
const fastSecondsPerSecond = 0.9;
export const openingPairWaitMs = segmentSeconds * fastSecondsPerSecond * 1000;
const tolerance = 0.05;

// A one-segment EVENT manifest cannot satisfy the same six-second buffer
// required below. A second segment often arrives before the next HLS refresh.
export function waitForOpeningPair(job: VideoJob): boolean {
  return Boolean(
    !job.incremental &&
    job.status === "generating" &&
    job.attempt === 1 &&
    job.preview_url &&
    job.assets_ready &&
    job.published_seconds > 0 &&
    job.published_seconds + tolerance <
      Math.min(fastLead, job.total_seconds ?? Infinity),
  );
}

export function openingBuffered(
  video: HTMLVideoElement,
  job: VideoJob,
  nativeHls: boolean,
  first: FirstBatch,
  now = performance.now(),
): boolean {
  if (video.readyState < video.HAVE_FUTURE_DATA) return false;
  if (job.status === "ready") return true;
  if (
    job.status !== "generating" ||
    !job.preview_url ||
    !job.preview_ready_to_play
  )
    return false;

  // Incremental scenes arrive in bursts. The renderer already checked the
  // next scene's deadline. Reusing the time spent waiting for that check as
  // an encoding rate would delay an already buffered opening a second time.
  // Native HLS with no visible ranges keeps the conservative fallback below.
  if (job.incremental && (!nativeHls || video.buffered.length > 0))
    return hasOpeningLead(video, job, fastLead, false);

  // A growing EVENT's video.duration is only its current prefix. Forecast
  // remaining work from measured narration and observed publication speed.
  // Retain a larger reserve for uncertain or slow generation.
  const gained = job.published_seconds - first.seconds;
  // Measure two distinct publication points on this worker before letting
  // a long prefix from a previous attempt qualify for autoplay.
  if (job.attempt > 1 && (first.retained || gained <= 0 || now <= first.time))
    return false;
  const cost = gained > 0 ? (now - first.time) / 1000 / gained : 1;
  const remaining = Math.max(
    0,
    (job.total_seconds ?? 0) - job.published_seconds,
  );
  const reserve = Math.max(0, cost - 1) * remaining;
  // A single fast interval can conceal a scene change. Require two
  // measurements, and keep the larger reserve if their average is slow.
  const { latest, previous } = first;
  let lead = 10 + reserve;
  if (
    !nativeHls &&
    job.assets_ready &&
    job.attempt === 1 &&
    previous &&
    latest &&
    latest.seconds === job.published_seconds &&
    latest.time > previous.time &&
    previous.time > first.time &&
    now - latest.time <= segmentSeconds * 1000 &&
    gained >= fastLead &&
    (latest.time - first.time) / 1000 <= gained * fastSecondsPerSecond
  ) {
    const recent =
      (latest.time - previous.time) /
      1000 /
      (latest.seconds - previous.seconds);
    if (recent <= fastSecondsPerSecond) {
      lead = fastLead;
    } else if (job.total_seconds != null) {
      // In a short lesson one more fragment can cover a temporary dip.
      // For a longer one, account for the full projected shortfall.
      const elapsed = (now - latest.time) / 1000;
      const shortfall = Math.max(0, recent - 1) * remaining;
      lead = fastLead + Math.max(segmentSeconds, shortfall - elapsed);
    }
  }
  return hasOpeningLead(video, job, lead, nativeHls);
}

function hasOpeningLead(
  video: HTMLVideoElement,
  job: VideoJob,
  reserve: number,
  allowUnreportedRanges: boolean,
) {
  const lead = Math.min(reserve, job.total_seconds ?? Infinity);
  if (job.published_seconds + tolerance < lead) return false;
  for (let i = 0; i < video.buffered.length; i++) {
    if (
      video.buffered.start(i) <= video.currentTime + tolerance &&
      video.buffered.end(i) > video.currentTime &&
      video.buffered.end(i) - video.currentTime + tolerance >= lead
    )
      return true;
  }
  // Native HLS may signal canplay before reporting its buffered ranges to JavaScript.
  return allowUnreportedRanges && video.buffered.length === 0;
}

// MSE can expose an AAC priming interval before the first video frame.
// Starting inside that empty range makes hls.js recover by skipping another
// 100 ms of the opener. Anchor to the first real frame before calling play.
export function alignOpeningFrame(video: HTMLVideoElement): boolean {
  if (video.seeking) return false;
  if (!video.paused || video.currentTime !== 0 || !video.buffered.length)
    return true;
  const first = video.buffered.start(0);
  if (!(first > 0.001 && first <= 0.05)) return true;
  video.currentTime = first;
  return !video.seeking;
}

export async function startSubmittedPlayback(
  video: HTMLVideoElement,
  stillCurrent: () => boolean,
): Promise<"audible" | "muted" | "manual" | undefined> {
  try {
    await video.play();
    return "audible";
  } catch (error) {
    if (!stillCurrent()) return;
    if (!(error instanceof DOMException && error.name === "NotAllowedError"))
      return "manual";
  }
  video.muted = true;
  try {
    await video.play();
    return "muted";
  } catch {
    if (!stillCurrent()) return;
    video.muted = false;
    return "manual";
  }
}
