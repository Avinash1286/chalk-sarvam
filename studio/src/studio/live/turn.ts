import type { LiveStep } from "./types";
import type { Feedback } from "./teachBack";
import type { Intent } from "./lesson";
import type { BoardContext, Step } from "./draw/Canvas.jsx";
export type Exchange = { question: string; answer: string };
export type Ask = {
  language: string;
  region?: string;
  question: string;
  previous: Exchange[];
  memory: Exchange[];
  level: "auto";
  intent: Intent;
  atMs: number;
  spoken?: boolean;
  canvas?: true;
  board?: BoardContext;
  style?: "playful" | "focused";
};
type Completed = {
  type: "done";
  feedback?: Feedback;
  timings?: { firstStepMs?: number; firstAudioMs?: number };
  notePages?: number[];
  noteSearch?: "local" | "semantic" | "fallback" | "unavailable";
};

// Report pages consulted for the entire completed answer. A page here
// doesn't imply every statement or every drawing came from that page.
export function answerNotes({ notePages, noteSearch }: Completed): string {
  if (noteSearch === "unavailable")
    return "The original PDF is unavailable. Chalk answered without looking up your notes.";
  if (!noteSearch && !notePages) return "";
  const fallback =
    noteSearch === "fallback"
      ? "Semantic search was unavailable. Chalk checked local matches. "
      : "";
  const pages = [
    ...new Set(
      (notePages ?? []).filter((n) => Number.isSafeInteger(n) && n > 0),
    ),
  ];
  if (!pages.length)
    return (
      fallback +
      "No matching passage was found in your notes. Try a page number or a key term."
    );
  return (
    fallback +
    "Chalk consulted " +
    (pages.length === 1 ? "page " : "pages ") +
    pages.join(", ") +
    " of your PDF for this answer."
  );
}
export type Part<T = LiveStep> =
  | { type: "step"; step: T; pcm?: string; audioPending?: boolean }
  | { type: "audio"; pcm?: string }
  | Completed
  | { type: "error" };
export async function* stream<T extends LiveStep | Step = LiveStep>(
  jobId: string,
  data: Ask,
  signal: AbortSignal,
): AsyncGenerator<Part<T>> {
  const start = performance.now();
  // Local duration samples only, with no lesson identifiers or question text.
  for (const phase of ["headers", "step", "audio", "workerStep", "workerAudio"])
    performance.clearMeasures("chalk.tutor." + phase);
  const record = (phase: string, elapsed = performance.now() - start) => {
    performance.measure("chalk.tutor." + phase, { start, duration: elapsed });
  };
  let steps = 0,
    voice = false,
    waiting = false;
  const res = await fetch("/v1/jobs/" + encodeURIComponent(jobId) + "/tutor", {
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Chalk-Request": "studio-v1",
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify(data),
    signal,
  });
  if (!res.ok || !res.body) throw Error("Unavailable");
  record("headers");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) throw Error("Incomplete");
      const rows = (pending + value).split("\n");
      pending = rows.pop()!;
      for (const line of rows) {
        // A final event may already be in memory when the listener interrupts.
        signal.throwIfAborted();
        const item: Part<T> = JSON.parse(line);
        if (item.type === "error") throw Error("Unavailable");
        if (waiting !== (item.type === "audio"))
          throw Error("Incomplete phrase");
        if (item.type === "step") {
          if (steps++ === 0) record("step");
          waiting = !!item.audioPending;
        } else if (item.type === "audio") {
          waiting = false;
          if (item.pcm && !voice) {
            voice = true;
            record("audio");
          }
        } else if (item.type === "done" && steps) {
          if ((data.intent === "teach_back") !== !!item.feedback)
            throw Error("Incomplete assessment");
          const times = item.timings;
          if (times?.firstStepMs != null)
            record("workerStep", times.firstStepMs);
          if (times?.firstAudioMs != null)
            record("workerAudio", times.firstAudioMs);
        } else throw Error("Incomplete");
        yield item;
        if (item.type === "done") return;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

// Let the opening stroke begin while the first phrase is crossing the
// network. Return the exact progress so audio can take over without a jump.
export function startOutline(
  signal: AbortSignal,
  draw: (fraction: number) => void,
  rate: () => number = () => 1,
) {
  let progress = 0;
  let last = performance.now();
  let frame = requestAnimationFrame(tick);
  function tick(now: number) {
    if (signal.aborted) return;
    progress = Math.min(0.08, progress + (Math.max(0, now - last) * rate()) / 5000);
    last = now;
    draw(progress);
    if (progress < 0.08) frame = requestAnimationFrame(tick);
  }
  return () => {
    cancelAnimationFrame(frame);
    return progress;
  };
}

export function illustrate(
  step: Pick<LiveStep, "say">,
  signal: AbortSignal,
  update: (n: number) => void,
  rate: () => number = () => 1,
) {
  const duration = Math.min(
    5400,
    Math.max(1900, Array.from(step.say).length * 40),
  );
  return new Promise<void>((resolve) => {
    let last = performance.now();
    let elapsed = 0;
    let id = 0;
    function finish() {
      cancelAnimationFrame(id);
      signal.removeEventListener("abort", finish);
      resolve();
    }
    function advance(now: number) {
      if (signal.aborted) return finish();
      elapsed += Math.max(0, now - last) * rate();
      last = now;
      const progress = Math.min(1, elapsed / duration);
      update(progress);
      if (progress === 1) finish();
      else id = requestAnimationFrame(advance);
    }
    signal.addEventListener("abort", finish);
    id = requestAnimationFrame(advance);
  });
}
