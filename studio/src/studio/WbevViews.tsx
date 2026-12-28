import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Film,
  Images,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Trash2,
} from "lucide-react";
import type { VideoJob } from "./api";
import { fileUrl } from "./api";
import { ScenePlayer } from "./ScenePlayer";
import type { SubmittedPlayback } from "./playback";
import { BrandMark } from "./WbevShell";
import { isActive, statusLabel } from "./jobPresentation";

const durationLabel = (seconds: number) =>
  `${Math.floor(Math.round(seconds) / 60)}:${String(Math.round(seconds) % 60).padStart(2, "0")}`;

const captions = [
  "The stick figures are doing stretches.",
  "The chalk would like a stunt double.",
  "One of the arrows missed its turn.",
  "Someone gave the eraser a speaking role.",
  "The circles are trying to look natural.",
  "The ruler insists it’s exactly right.",
  "The dotted line is connecting with friends.",
  "The whiteboard has stage fright.",
  "A tiny light bulb just had an idea.",
  "The question mark is having second thoughts.",
  "The chalk dust is settling an argument.",
  "The arrows agreed to get to the point.",
  "A square is thinking outside itself.",
  "The stick figures want pockets.",
  "The eraser forgot its lines.",
  "The diagram is looking for its good side.",
  "The pencil is making a very fine point.",
  "The dots are rehearsing their big reveal.",
  "The triangle just found its best angle.",
  "A doodle is asking for top billing.",
];

function GenerationCaption() {
  // Shuffle once per job. Polling the job must not restart the rotation.
  const [lines] = useState(() => {
    const shuffled = [...captions];
    for (let i = shuffled.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [shuffled[i], shuffled[j]] = [shuffled[j], shuffled[i]];
    }
    return shuffled;
  });
  const [index, setIndex] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (!document.hidden) setIndex((i) => (i + 1) % lines.length);
    }, 6000);
    return () => window.clearInterval(timer);
  }, [lines]);
  return <p className="text-sm font-medium">{lines[index]}</p>;
}

function JobResponse({
  tutorEnabled,
  voiceName,
  languageName,
  job,
  playback,
  onResume,
  onDelete,
}: {
  tutorEnabled: boolean;
  voiceName?: string;
  languageName?: string;
  job: VideoJob;
  playback: SubmittedPlayback | null;
  onResume: (job: VideoJob) => Promise<void>;
  onDelete: (job: VideoJob) => void;
}) {
  const [resuming, setResuming] = useState(false);
  const [error, setError] = useState("");
  const done = job.status === "ready",
    failed = job.status === "failed";
  const canResume = failed && job.failure?.resumable === true;
  const StatusIcon = done ? CheckCircle2 : failed ? AlertTriangle : Loader2;
  async function resume() {
    setResuming(true);
    setError("");
    try {
      await onResume(job);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not resume this video.",
      );
    } finally {
      setResuming(false);
    }
  }
  return (
    <div className="flex gap-2 sm:gap-3">
      <span className="mt-0.5 hidden shrink-0 sm:block">
        <BrandMark size={30} />
      </span>
      <div className="min-w-0 flex-1 space-y-3">
        <span
          role="status"
          aria-live="polite"
          aria-atomic="true"
          aria-label={`Generation status: ${statusLabel(job)}`}
          className={
            "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium " +
            (done
              ? "bg-emerald-500/12 text-emerald-700"
              : failed
                ? "bg-destructive/12 text-destructive"
                : "bg-amber-500/12 text-amber-700")
          }
        >
          <StatusIcon
            className={"size-3.5 " + (!done && !failed ? "animate-spin" : "")}
          />
          {statusLabel(job)}
        </span>
        {(done || job.preview_url) && (
          <ScenePlayer
            tutorEnabled={tutorEnabled}
            key={job.id + ":" + (playback?.key ?? "library")}
            job={job}
            playback={playback}
          />
        )}
        {!done &&
          (failed ? (
            <div
              role="alert"
              className="flex flex-col items-start gap-2 rounded-2xl border border-destructive/30 bg-destructive/5 p-5"
            >
              <div className="flex items-center gap-2 font-medium text-destructive">
                <AlertTriangle className="size-4" />
                Generation stopped
              </div>
              <p className="text-sm text-muted-foreground">
                {job.failure?.reason || "The lesson could not be completed."}
              </p>
            </div>
          ) : (
            <section
              aria-label="Video progress"
              className="rounded-2xl border border-border bg-card p-4 sm:p-5"
            >
              <GenerationCaption />
              {job.scene_count > 0 && (
                <div aria-hidden="true" className="mt-3 flex gap-1">
                  {Array.from({ length: job.scene_count }, (_, i) => (
                    <span
                      key={i}
                      className={
                        "h-1.5 flex-1 rounded-full " +
                        (i < job.preview_scene_count
                          ? "bg-primary"
                          : "bg-secondary")
                      }
                    />
                  ))}
                </div>
              )}
              {job.scene_count > 0 && (
                <div
                  role="status"
                  className="mt-2 text-xs text-muted-foreground"
                >
                  <p>
                    {job.preview_scene_count} of {job.scene_count}{" "}
                    {job.scene_count === 1 ? "scene" : "scenes"} available
                  </p>
                </div>
              )}
            </section>
          ))}

        <div className="flex flex-wrap gap-1 text-xs text-muted-foreground">
          {[
            ...(job.voice
              ? [
                  "Sarvam 105B",
                  "P-Image-2",
                  languageName || job.language,
                  voiceName || job.voice,
                ]
              : []),
            ...(job.total_seconds || job.target_duration_seconds
              ? [
                  durationLabel(
                    (job.total_seconds ?? job.target_duration_seconds)!,
                  ),
                ]
              : []),
          ].map((value, i) => (
            <span
              key={i}
              className="max-w-full truncate rounded-full bg-secondary px-2 py-1"
            >
              {value}
            </span>
          ))}
        </div>
        <div className="flex flex-wrap gap-2 [&>*]:min-h-11">
          {canResume && (
            <button
              type="button"
              onClick={() => {
                void resume();
              }}
              disabled={resuming}
              className="inline-flex items-center justify-center gap-2 rounded-md bg-secondary px-4 text-xs font-medium text-secondary-foreground transition-colors hover:bg-secondary/80 disabled:opacity-50"
            >
              <RotateCcw
                className={"size-4 " + (resuming ? "animate-spin" : "")}
              />
              {resuming ? "Resuming…" : "Resume"}
            </button>
          )}
          {done && (
            <a
              className="inline-flex items-center justify-center gap-2 rounded-md bg-primary px-4 text-xs font-medium text-primary-foreground transition-colors hover:bg-primary/90"
              href={fileUrl(job) + "?download=1"}
              download
            >
              <Download className="size-4" />
              Download MP4
            </a>
          )}
          <button
            type="button"
            onClick={() => onDelete(job)}
            className="inline-flex items-center justify-center gap-2 rounded-md border border-border bg-card px-4 text-xs font-medium text-muted-foreground transition-colors hover:border-destructive/40 hover:bg-destructive/10 hover:text-destructive"
          >
            <Trash2 className="size-4" aria-hidden="true" />
            Delete
          </button>
        </div>
        {error && (
          <p className="text-sm text-destructive" role="alert">
            {error}
          </p>
        )}
        {isActive(job) && (
          <p className="text-xs text-muted-foreground">
            You can leave this chat and return later. Your video keeps
            generating in the background.
          </p>
        )}
      </div>
    </div>
  );
}

export function ChatView({
  tutorEnabled,
  voiceName,
  languageName,
  job,
  playback,
  composer,
  hasNotes,
  onExample,
  onResume,
  onDelete,
  locked,
}: {
  tutorEnabled: boolean;
  voiceName?: string;
  languageName?: string;
  job?: VideoJob;
  playback: SubmittedPlayback | null;
  composer: ReactNode;
  hasNotes: boolean;
  onExample: (topic: string) => void;
  onResume: (job: VideoJob) => Promise<void>;
  onDelete: (job: VideoJob) => void;
  locked: boolean;
}) {
  if (!job)
    return (
      <div className="scrollbar-thin flex h-full flex-col items-center justify-start overflow-y-auto px-4 py-6 sm:py-8">
        <div className="my-auto w-full max-w-2xl shrink-0">
          <div className="mb-5 flex flex-col items-center text-center sm:mb-8">
            <BrandMark
              size={92}
              className="mb-4 size-16 sm:mb-6 sm:size-[92px]"
            />
            <h1 className="text-3xl font-bold tracking-tight text-foreground sm:text-5xl">
              What should <span className="text-primary">Chalk AI</span> make
              clear?
            </h1>
            <p className="mt-3 max-w-md text-muted-foreground">
              Type or speak a question. Chalk AI explains it step by step with
              whiteboard drawings and narration in your chosen language.
            </p>
            <ul
              aria-label="What to expect"
              className="mt-4 flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs font-medium text-muted-foreground"
            >
              <li>Whiteboard scenes</li>
              <li>Synced narration</li>
              <li>Downloadable MP4</li>
            </ul>
          </div>
          {composer}
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            {[
              "How neurons communicate",
              "How DNA sequencing works",
              "Why the sky is blue",
            ].map((example) => (
              <button
                key={example}
                type="button"
                disabled={locked}
                onClick={() => onExample(example)}
                className="flex min-h-11 items-center gap-1.5 rounded-full border border-border bg-card px-3 py-2 text-xs text-muted-foreground shadow-sm transition-colors hover:bg-accent hover:text-foreground disabled:opacity-50"
              >
                <Sparkles className="size-3" />
                {example}
              </button>
            ))}
          </div>
        </div>
      </div>
    );
  // Reading a source or answering a quiz needs the full viewport. Keep the
  // follow-up form in the same scrolling area as a lesson from notes.
  const study = hasNotes || Boolean(job.study);
  return (
    <div
      key={job.id}
      className={
        "flex h-full flex-col" +
        (study ? " scrollbar-thin overflow-y-auto" : "")
      }
    >
      <div
        className={
          study
            ? "grow shrink-0"
            : "scrollbar-thin min-h-0 flex-1 overflow-y-auto"
        }
      >
        <div className="mx-auto w-full max-w-2xl space-y-6 px-3 py-5 sm:px-4 sm:py-8">
          <div className="flex justify-end">
            <div className="max-w-[85%] whitespace-pre-wrap [overflow-wrap:anywhere] rounded-2xl rounded-tr-md bg-primary px-4 py-2.5 text-primary-foreground">
              {job.topic}
            </div>
          </div>
          <JobResponse
            tutorEnabled={tutorEnabled}
            voiceName={voiceName}
            languageName={languageName}
            key={job.id}
            job={job}
            playback={playback}
            onResume={onResume}
            onDelete={onDelete}
          />
        </div>
      </div>
      <div
        className={
          "shrink-0 border-t border-border bg-background/80 px-3 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] backdrop-blur sm:px-4" +
          (study ? "" : " scrollbar-thin max-h-[50%] overflow-y-auto")
        }
      >
        <div className="mx-auto w-full max-w-2xl">{composer}</div>
      </div>
    </div>
  );
}

function GalleryCard({
  job,
  onOpen,
  onDelete,
}: {
  job: VideoJob;
  onOpen: (id: string) => void;
  onDelete: (job: VideoJob) => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [preview, setPreview] = useState(false);
  const [missing, setMissing] = useState(false);
  const poster = missing ? undefined : job.poster;
  // Older renders have no separate thumbnail. Seek to a drawn frame only for
  // visible cards, keeping the whole library from loading its movies at once.
  const still = Math.max(0, Math.min(12, (job.total_seconds ?? 12) * 0.85));
  const [frameReady, setFrameReady] = useState(false);
  useEffect(() => {
    const v = videoRef.current;
    if (poster || !v) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      observer.disconnect();
      if (v.paused) v.currentTime = still;
      v.preload = "metadata";
    });
    observer.observe(v);
    return () => observer.disconnect();
  }, [poster, still]);
  return (
    <div className="group flex flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-sm transition-all hover:-translate-y-0.5 hover:shadow-md">
      <button
        type="button"
        onClick={() => onOpen(job.id)}
        title={job.topic}
        aria-label={`Open video: ${job.title || job.topic}`}
        onMouseEnter={() => {
          if (window.matchMedia("(prefers-reduced-motion: reduce)").matches)
            return;
          const v = videoRef.current;
          if (v) {
            v.currentTime = 0.6;
            void v.play().catch(() => {});
          }
        }}
        onMouseLeave={() => {
          const v = videoRef.current;
          if (v) {
            setPreview(false);
            v.pause();
            if (!poster) v.currentTime = still;
          }
        }}
        className="flex flex-1 flex-col text-left"
      >
        <div className="relative aspect-video w-full overflow-hidden bg-white">
          {!poster && !frameReady && (
            <div className="absolute inset-0 grid place-items-center bg-secondary">
              <BrandMark size={44} />
            </div>
          )}
          {poster && (
            <img
              src={poster}
              alt=""
              loading="lazy"
              onError={() => setMissing(true)}
              className="absolute inset-0 size-full object-contain"
            />
          )}
          <video
            crossOrigin="use-credentials"
            ref={videoRef}
            src={fileUrl(job)}
            muted
            playsInline
            preload="none"
            onSeeked={() => setFrameReady(true)}
            onPlaying={() => setPreview(true)}
            onPause={() => setPreview(false)}
            tabIndex={-1}
            aria-hidden="true"
            className={
              "relative size-full object-cover" +
              (!preview && (poster || !frameReady) ? " opacity-0" : "")
            }
          />
          <span className="absolute inset-0 flex items-center justify-center bg-black/0 opacity-0 transition-opacity group-hover:bg-black/20 group-hover:opacity-100 group-focus-within:bg-black/20 group-focus-within:opacity-100">
            <span className="flex size-11 items-center justify-center rounded-full bg-white/90 text-primary">
              <Play className="size-5" />
            </span>
          </span>
          {job.total_seconds && (
            <span className="absolute bottom-2 right-2 rounded-md bg-black/70 px-1.5 py-0.5 text-xs font-medium text-white">
              {durationLabel(job.total_seconds)}
            </span>
          )}
        </div>
        <div className="px-3 pt-3 pb-1">
          <p className="line-clamp-2 text-sm font-medium text-foreground">
            {job.title || job.topic}
          </p>
        </div>
      </button>
      <div className="flex items-center gap-1.5 px-3 pb-2.5 pt-1 text-xs text-muted-foreground">
        <span>Your video</span>
        <span className="rounded-full bg-primary/10 px-1.5 py-0.5 font-medium text-primary">
          You
        </span>
        <button
          type="button"
          onClick={() => onDelete(job)}
          aria-label={`Delete ${job.title || job.topic}`}
          title="Delete video and chat"
          className="ml-auto flex size-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-destructive/10 hover:text-destructive"
        >
          <Trash2 className="size-3.5" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}

export function GalleryView({
  jobs,
  onOpen,
  onDelete,
  onRefresh,
  loading,
  error,
}: {
  jobs: VideoJob[];
  onOpen: (id: string) => void;
  onDelete: (job: VideoJob) => void;
  onRefresh: () => void;
  loading: boolean;
  error: string | null;
}) {
  const done = jobs.filter((job) => job.status === "ready" && job.download_url);
  return (
    <div className="scrollbar-thin h-full overflow-y-auto">
      <div className="mx-auto w-full max-w-5xl px-4 py-5 sm:px-6 sm:py-8">
        <div className="mb-6 flex items-center gap-2.5">
          <span className="flex size-9 items-center justify-center rounded-xl bg-secondary text-secondary-foreground">
            <Images className="size-5" />
          </span>
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-foreground">
              Gallery
            </h1>
            <p className="text-sm text-muted-foreground">
              {loading && !jobs.length
                ? "Loading finished videos…"
                : `${done.length} finished video${done.length === 1 ? "" : "s"}`}
            </p>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            aria-label="Refresh gallery"
            className="ml-auto flex size-11 items-center justify-center rounded-xl text-muted-foreground hover:bg-accent disabled:opacity-50"
          >
            <RefreshCw
              className={"size-4 " + (loading ? "animate-spin" : "")}
            />
          </button>
        </div>
        {error && (
          <p
            role="alert"
            className="mb-4 rounded-xl border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive"
          >
            {error} Your saved videos are still available.
          </p>
        )}
        {loading && !jobs.length ? (
          <div
            role="status"
            className="flex items-center justify-center gap-2 rounded-2xl border border-dashed border-border py-20 text-sm text-muted-foreground"
          >
            <Loader2 className="size-5 animate-spin" />
            Loading the gallery…
          </div>
        ) : !done.length ? (
          <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border border-dashed border-border px-4 py-20 text-center">
            <Film className="size-8 text-muted-foreground" />
            <p className="text-sm text-muted-foreground">
              No finished videos yet. Start a chat to create your first
              explainer.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {done.map((job) => (
              <GalleryCard
                key={job.id}
                job={job}
                onOpen={onOpen}
                onDelete={onDelete}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
