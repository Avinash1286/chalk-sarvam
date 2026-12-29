export type Region = {
  id: string;
  atMs?: number;
  kind: "graphic" | "text";
  label: string;
  box: [number, number, number, number];
};
export type Cue = {
  tutor: boolean;
  hasNotes?: boolean;
  tutorLanguages?: Record<string, string>;
  atMs: number;
  title: string;
  language: string;
  scene: number;
  heading: string;
  phrase: string;
  previousPhrase?: string;
  history: string[];
  startMs: number;
  endMs: number;
  regions: Region[];
};
export function clock(seconds: number) {
  return (
    Math.floor(seconds / 60) +
    ":" +
    String(Math.floor(seconds % 60)).padStart(2, "0")
  );
}
export function hold(
  video: HTMLVideoElement,
  published: number,
  requestedMs?: number,
) {
  video.pause();
  const time = video.currentTime;
  const rate = video.playbackRate;
  const controls = video.controls;
  video.controls = false;
  const atMs = Math.max(
    0,
    Math.min(Math.floor(published * 1000) - 1, requestedMs ?? Math.floor(time * 1000)),
  );
  function restore() {
    video.pause();
    if (video.readyState && video.currentTime !== time)
      video.currentTime = time;
    video.playbackRate = rate;
  }
  function release() {
    restore();
    video.controls = controls;
  }
  return { video, time, rate, atMs, restore, release };
}
export type Pause = ReturnType<typeof hold>;
