import {
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type Hls from "hls.js";
import { StudyGuide } from "./StudyGuide";
import { BookOpen, Presentation, PenLine, Volume2 } from "lucide-react";
import { newSession } from "./live/lesson";
import { LiveSound } from "./live/sound";
import { InlineTutor, Moment, type ReviewMode } from "./live/ReviewPanel";
import { LessonViews } from "./LessonViews";
import { teachOutcome, visualOutcome } from "./revision";
import { hold, type Pause } from "./live/moment";
import { loadHls, workerPath } from "./hls";
import { fileUrl, mediaUrl } from "./api";
import type { VideoJob } from "./api";
import { isActive } from "./jobPresentation";
import { SaveForReview, useMemory } from "./Memory";
import { frameAt, reviewTarget } from "./coachJump";
import {
  alignOpeningFrame,
  hasLocalOpening,
  observePublication,
  openingBuffered,
  openingNetwork,
  openingPairWaitMs,
  startSubmittedPlayback,
  waitForOpeningPair,
} from "./playback";
import type { FirstBatch, SubmittedPlayback } from "./playback";

type Issue = "unsupported" | "playback";

export function ScenePlayer({
  tutorEnabled,
  onEnterTutor,
  children,
  job,
  playback,
}: {
  tutorEnabled: boolean;
  onEnterTutor: () => void;
  children: (player: ReactNode) => ReactNode;
  job: VideoJob;
  playback: SubmittedPlayback | null;
}) {
  const videoRef = useRef<HTMLVideoElement | null>(playback?.video ?? null);
  const host = useRef<HTMLDivElement>(null);
  const nativeHls = useRef(false);
  const positioned = useRef(false);
  const firstBatch = useRef<FirstBatch | null>(null);
  const transfers = useRef<ReturnType<typeof openingNetwork> | null>(null);
  const pendingManifest = useRef<(() => void) | null>(null);
  const connection = useRef<AbortSignal | null>(null);
  const memory = useMemory();
  const target = useRef(reviewTarget(memory.jump, job, tutorEnabled));
  const bookmark = useRef({
    time: memory.jump?.job === job.id ? memory.jump.atMs / 1000 : 0,
    playing: false,
  });
  const [session] = useState(newSession);
  const held = useRef<Pause | null>(null);
  const replaying = useRef(false);
  const [review, setReview] = useState<Pause | null>(null);
  const [mode, setMode] = useState<ReviewMode>("review");
  const [tutorPause, setTutorPause] = useState<Pause | null>(null);
  const wasPlaying = useRef(false);
  const asking = mode === "ask" && review !== null;
  const [sound] = useState(() => new LiveSound());
  useLayoutEffect(() => () => sound.close(), [sound]);
  function pauseHere(action: ReviewMode = "review", requestedMs?: number) {
    const video = videoRef.current!;
    if (held.current) {
      // A short review may be replaying the preceding line. Always ask
      // about the original bookmark, not the moving replay position.
      if (action !== "ask" || mode !== "review") return;
      replaying.current = false;
      held.current.restore();
    } else {
      if (playback && video.readyState < video.HAVE_CURRENT_DATA) return;
      playback?.claim();
      wasPlaying.current = !video.paused && !video.ended;
      held.current = hold(video, job.published_seconds, requestedMs);
    }
    if (action === "ask") {
      onEnterTutor();
      setTutorPause(held.current);
    }
    setMode(action);
    setOpening(false);
    setReview(held.current);
  }
  function leave(resume: boolean, keepBoard = false) {
    const pause = held.current;
    if (!pause) return;
    replaying.current = false;
    sound.close();
    if (mode === "ask" && !keepBoard) setTutorPause(null);
    pause.release();
    held.current = null;
    setReview(null);
    if (resume) void pause.video.play().catch(() => setStartControl("manual"));
  }
  // A person already watching can play through ENDLIST as the download becomes ready.
  const [openedLive] = useState(() =>
    Boolean(job.preview_url && job.status !== "ready"),
  );
  const [issue, setIssue] = useState<Issue | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [frameReady, setFrameReady] = useState(false);
  const [opening, setOpening] = useState(Boolean(playback));
  const [attempt, setAttempt] = useState(0);
  const [startControl, setStartControl] = useState<"muted" | "manual" | null>(
    null,
  );
  const [preferFile, setPreferFile] = useState(false);
  const live = Boolean(
    openedLive && !(job.status === "ready" && (preferFile || issue)),
  );
  const source = new URL(
    live ? mediaUrl(job, true) : fileUrl(job),
    location.origin,
  ).href;
  useLayoutEffect(() => {
    const video = videoRef.current ?? document.createElement("video");
    videoRef.current = video;
    video.crossOrigin = "use-credentials";
    video.controls = true;
    video.playsInline = true;
    video.className =
      "aspect-video w-full scroll-my-2 object-contain [&:not(:fullscreen)]:max-h-[max(160px,calc(100dvh-120px))]";
    host.current?.append(video);
    return () => {
      video.remove();
    };
  }, []);
  // A long chapter prompt or rotating a phone while on the board can push
  // the player below the fold. Don't follow playback or interrupt typing.
  useLayoutEffect(() => {
    if (!asking && !document.activeElement?.closest("form"))
      videoRef.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [asking]);
  useLayoutEffect(() => {
    const video = videoRef.current!;
    video.setAttribute(
      "aria-label",
      `Whiteboard explainer: ${job.title || job.topic}`,
    );
    video.preload = playback || live || target.current ? "auto" : "metadata";
  }, [job.title, job.topic, playback, live]);

  const isCurrent = useEffectEvent(
    (intent: SubmittedPlayback) =>
      !held.current &&
      intent === playback &&
      intent.video.isConnected &&
      !document.hidden,
  );
  const tryStart = useEffectEvent(() => {
    const video = videoRef.current!;
    const signal = connection.current;
    // A coach link opens once, only after the requested drawing has decoded.
    const request = target.current;
    if (
      request &&
      !held.current &&
      !playback &&
      !live &&
      signal &&
      !signal.aborted &&
      !document.hidden &&
      frameAt(video, request.atMs)
    ) {
      target.current = null;
      pauseHere(request.mode, request.atMs);
      return;
    }
    firstBatch.current = observePublication(firstBatch.current, job);
    if (live && playback && opening) {
      playback.mark("published");
      if (job.preview_ready_to_play) playback.mark("ready");
      if (hasLocalOpening(video, job.total_seconds)) playback.mark("buffered");
    }
    if (
      held.current ||
      !playback ||
      !opening ||
      document.hidden ||
      !signal ||
      signal.aborted ||
      !openingBuffered(
        video,
        job,
        nativeHls.current,
        firstBatch.current,
        performance.now(),
        transfers.current?.lead(job.total_seconds),
      )
    )
      return;
    if (video.seeking) return;
    if (live && !nativeHls.current && !positioned.current) {
      positioned.current = true;
      if (!alignOpeningFrame(video)) return;
    }
    if (!playback.claim()) return;
    const current = () => !signal.aborted && isCurrent(playback);
    if (live) playback.mark("play");
    void startSubmittedPlayback(video, current).then((result) => {
      if (current() && (result === "muted" || result === "manual"))
        setStartControl(result);
    });
  });
  useEffect(() => {
    tryStart();
  }, [
    job.preview_ready_to_play,
    job.assets_ready,
    job.attempt,
    job.published_seconds,
    job.total_seconds,
    job.status,
    playback,
  ]);

  const onPlay = useEffectEvent(() => {
    target.current = null;
    if (held.current && !replaying.current) return videoRef.current!.pause();
    positioned.current = true;
    setOpening(false);
    playback?.claim();
  });
  const onStall = useEffectEvent(() => {
    if (live && isActive(job)) setWaiting(true);
  });
  const onLoaded = useEffectEvent(() => {
    setFrameReady(true);
    if (!live) setPreferFile(true);
    setIssue(null);
    setWaiting(false);
    tryStart();
  });
  useEffect(() => {
    const video = videoRef.current!;
    const events = new AbortController();
    const options = { signal: events.signal };
    video.addEventListener("loadeddata", onLoaded, options);
    video.addEventListener("canplay", tryStart, options);
    video.addEventListener("seeked", tryStart, options);
    video.addEventListener("progress", tryStart, options);
    video.addEventListener("play", onPlay, options);
    video.addEventListener(
      "playing",
      () => {
        if (openedLive) playback?.mark("playing");
        setWaiting(false);
        setStartControl((current) => (current === "manual" ? null : current));
      },
      options,
    );
    video.addEventListener("pause", () => setWaiting(false), options);
    video.addEventListener("waiting", () => setWaiting(true), options);
    video.addEventListener("stalled", onStall, options);
    video.addEventListener("ended", onStall, options);
    video.addEventListener(
      "volumechange",
      () => {
        if (!video.muted)
          setStartControl((current) => (current === "muted" ? null : current));
      },
      options,
    );
    document.addEventListener("visibilitychange", tryStart, options);
    return () => events.abort();
  }, []);
  const retry = () => {
    if (job.status === "ready") setPreferFile(true);
    setIssue(null);
    setAttempt((n) => n + 1);
  };

  const batching = useEffectEvent(
    () => Boolean(playback) && attempt === 0 && waitForOpeningPair(job),
  );
  useEffect(() => {
    if (!batching()) pendingManifest.current?.();
  }, [
    job.published_seconds,
    job.status,
    job.attempt,
    job.assets_ready,
    playback,
  ]);

  const onPublication = useEffectEvent(() => {
    if (live && issue === "playback") retry();
  });
  // Reconnect a failed player when the server announces a longer event.
  useEffect(() => {
    onPublication();
  }, [job.published_seconds]);

  useEffect(() => {
    const video = videoRef.current!;
    const controller = new AbortController();
    setFrameReady(false);
    connection.current = controller.signal;
    nativeHls.current = false;
    transfers.current = null;
    let hls: Hls | undefined;
    let openingTimer: number | undefined;
    let disposed = false;
    let recoveredMedia = false;
    const saved = bookmark.current;
    const restore = () => {
      if (held.current) held.current.restore();
      else if (saved.time > 0) video.currentTime = saved.time;
      else if (
        nativeHls.current &&
        video.seekable.length &&
        video.currentTime > video.seekable.start(0)
      ) {
        // Native players may initially position an EVENT playlist at its live edge.
        video.currentTime = video.seekable.start(0);
      }
      if (!held.current && saved.playing) {
        void video.play().catch(() => {
          if (!disposed) setStartControl("manual");
        });
      }
    };
    const fail = () => {
      if (!disposed) setIssue("playback");
    };
    video.addEventListener("loadedmetadata", restore, { once: true });
    const attachNativeSource = () => {
      nativeHls.current = live;
      video.addEventListener("error", fail);
      video.src = source;
    };
    // Chromium can advertise native HLS but start a growing EVENT at the live
    // edge. Prefer the explicit start position on MediaSource-capable players.
    if (
      !live ||
      (typeof MediaSource === "undefined" &&
        video.canPlayType("application/vnd.apple.mpegurl"))
    ) {
      attachNativeSource();
    } else {
      void loadHls()
        .then(({ default: HLS }) => {
          if (disposed) return;
          if (!HLS.isSupported()) {
            if (video.canPlayType("application/vnd.apple.mpegurl"))
              attachNativeSource();
            else setIssue("unsupported");
            return;
          }
          // HLS.js resolves the relative playlist entries to absolute URLs.
          const directory = new URL(".", source).href;
          const player = new HLS({
            enableWorker: true,
            workerPath,
            startFragPrefetch: true,
            startPosition: saved.time,
            lowLatencyMode: false,
            liveSyncMode: "buffered",
            xhrSetup(xhr, url) {
              if (!url.startsWith(directory)) throw new Error("Invalid stream");
              xhr.withCredentials = true;
            },
          });
          hls = player;
          const network = openingNetwork();
          transfers.current = network;
          player.once(HLS.Events.MANIFEST_LOADED, () =>
            playback?.mark("manifest"),
          );
          player.on(HLS.Events.FRAG_LOADED, (_, { frag }) => {
            if (frag.type !== "main" || typeof frag.sn !== "number") return;
            const { start, end } = frag.stats.loading;
            network.sample(frag.sn, frag.duration, end - start);
          });
          player.on(HLS.Events.FRAG_BUFFERED, tryStart);
          player.on(HLS.Events.ERROR, (_, error) => {
            if (!error.fatal) return;
            if (error.type === HLS.ErrorTypes.MEDIA_ERROR && !recoveredMedia) {
              recoveredMedia = true;
              player.recoverMediaError();
            } else fail();
          });
          const open = () => {
            pendingManifest.current = null;
            window.clearTimeout(openingTimer);
            if (disposed) return;
            try {
              player.loadSource(source);
              player.attachMedia(video);
            } catch {
              fail();
            }
          };
          // Give the next fragment its normal fast-encoder window. Open
          // even if detail polling stalls, then leave HLS in full control.
          if (batching() && saved.time === 0) {
            pendingManifest.current = open;
            openingTimer = window.setTimeout(open, openingPairWaitMs);
          } else open();
        })
        .catch(fail);
    }
    return () => {
      disposed = true;
      pendingManifest.current = null;
      window.clearTimeout(openingTimer);
      controller.abort();
      if (video.readyState || video.currentTime > 0) {
        bookmark.current = {
          time: video.currentTime,
          playing: !video.paused && !video.ended,
        };
      }
      video.removeEventListener("loadedmetadata", restore);
      video.removeEventListener("error", fail);
      hls?.destroy();
      video.removeAttribute("src");
      video.load();
    };
  }, [live, source, attempt]);

  function playWithSound() {
    const video = videoRef.current!;
    video.muted = false;
    setStartControl(null);
    if (startControl === "manual")
      void video.play().catch(() => setStartControl("manual"));
  }

  const available = Math.floor(job.published_seconds);
  const prefix =
    Math.floor(available / 60) + ":" + String(available % 60).padStart(2, "0");
  const waitingForScenes = live && waiting && isActive(job);
  const canAsk =
    !issue && job.published_seconds > 0 && (!playback || frameReady);
  const player = (
    <div className="space-y-2">
      <div className="relative overflow-hidden rounded-2xl border border-border bg-black shadow-sm">
        <div ref={host} />
        {waitingForScenes ? (
          <div
            role="status"
            aria-live="polite"
            className="pointer-events-none absolute inset-x-0 bottom-12 flex justify-center px-4"
          >
            <span className="rounded-full bg-black/80 px-3.5 py-1.5 text-xs font-medium text-white shadow">
              Next scene is being drawn…
            </span>
          </div>
        ) : null}
      </div>
      {startControl && !issue && !review && (
        <button
          type="button"
          onClick={playWithSound}
          className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-primary px-4 text-sm font-medium text-primary-foreground"
        >
          <Volume2 size={17} aria-hidden />
          {startControl === "muted" ? "Unmute narration" : "Play with sound"}
        </button>
      )}
      {review && mode !== "ask" ? (
        <Moment
          mode={mode}
          sound={sound}
          onTeachBack={(result) =>
            void memory.save(job.id, teachOutcome(result))
          }
          onVisualAttempt={(result) =>
            void memory.save(job.id, visualOutcome(result))
          }
          session={session}
          jobId={job.id}
          pause={review}
          leave={leave}
          replaying={replaying}
        />
      ) : (
        !issue &&
        job.published_seconds > 0 && (
          <div className="moment-row moment-actions">
            {tutorEnabled && (
              <button
                className="moment-launch moment-ask"
                type="button"
                title="Pause to ask a question by text or voice"
                onClick={() => pauseHere("ask")}
                disabled={Boolean(playback) && !frameReady}
              >
                <PenLine size={16} /> Ask Chalk
              </button>
            )}
            {tutorEnabled &&
              job.status === "ready" &&
              job.sceneEnds.length > 0 && (
                <button
                  className="moment-launch"
                  type="button"
                  aria-haspopup="dialog"
                  onClick={() => pauseHere("teach")}
                  disabled={Boolean(playback) && !frameReady}
                >
                  <Presentation size={16} /> Teach back
                </button>
              )}
            <button
              className="moment-launch moment-review"
              type="button"
              onClick={() => pauseHere()}
              disabled={Boolean(playback) && !frameReady}
            >
              <BookOpen size={16} /> Pause &amp; review
            </button>
          </div>
        )
      )}
      {review && !asking ? (
        <SaveForReview key={review.atMs} job={job.id} atMs={review.atMs} />
      ) : (
        job.status === "ready" && <SaveForReview job={job.id} />
      )}
      {job.study && (
        <StudyGuide
          videoRef={videoRef}
          onPractice={() => {
            if (held.current) return;
            playback?.claim();
            videoRef.current?.pause();
            setOpening(false);
          }}
          job={job}
          locked={Boolean(review || issue || (playback && !frameReady))}
          onSeek={(seconds) => {
            const video = videoRef.current;
            if (
              !video ||
              held.current ||
              video.readyState < video.HAVE_METADATA
            )
              return;
            positioned.current = true;
            video.currentTime = seconds;
          }}
        />
      )}
      {issue ? (
        <p role="status" className="text-sm text-muted-foreground">
          {live && issue === "unsupported" ? (
            "This browser can play the MP4 when generation finishes."
          ) : (
            <>
              {live
                ? "The preview could not be loaded."
                : "The video could not be loaded."}{" "}
              <button
                type="button"
                className="font-medium text-foreground underline"
                onClick={retry}
              >
                Retry playback
              </button>
            </>
          )}
        </p>
      ) : live && isActive(job) && !waitingForScenes ? (
        <p role="status" className="text-xs text-muted-foreground">
          {opening && !startControl
            ? "Buffering the opening…"
            : `${prefix} available`}
        </p>
      ) : null}
    </div>
  );
  const video = children(player);
  if (!tutorEnabled) return video;
  return (
    <LessonViews
      video={video}
      canAsk={canAsk}
      asking={asking}
      switchView={(liveTutor) => {
        if (liveTutor) pauseHere("ask");
        else leave(wasPlaying.current, true);
      }}
      tutor={
        tutorPause && (
          <InlineTutor
            active={asking}
            jobId={job.id}
            session={session}
            pause={tutorPause}
            leave={(resume) => leave(resume, true)}
            onTeachBack={
              job.status === "ready" && job.sceneEnds.length
                ? (result) => void memory.save(job.id, teachOutcome(result))
                : undefined
            }
          />
        )
      }
    />
  );
}
