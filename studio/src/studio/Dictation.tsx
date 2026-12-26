import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Mic, Square, X } from "lucide-react";
import { ApiError, transcribe } from "./api";
import { recordVoice, voiceLimit } from "./voice";

function message(error: unknown) {
  if (error instanceof ApiError) return error.message;
  if (error instanceof DOMException) {
    switch (error.name) {
      case "NotAllowedError":
        return "Allow microphone access in your browser settings or type your question.";
      case "NotFoundError":
        return "No microphone found. Connect one or type your question.";
      case "NotReadableError":
        return "The microphone stopped. Check your device or close other apps using it.";
      case "NotSupportedError":
        return "Voice input needs HTTPS or localhost and a browser that supports recording.";
      case "DataError":
        return "That recording was too short. Say your question before stopping.";
    }
  }
  return "Voice input was interrupted. Your draft is unchanged.";
}

type Phase = "idle" | "permission" | "recording" | "transcribing";

export function useDictation(
  language: string,
  onTranscript: (text: string) => void,
) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState("");
  const [review, setReview] = useState(false);
  const session = useRef<AbortController | null>(null);
  const stop = useRef<(() => void) | null>(null);
  const cancel = useCallback(() => {
    session.current?.abort();
    session.current = null;
    stop.current = null;
    setPhase("idle");
    setError("");
    setReview(false);
  }, []);
  useEffect(() => {
    const hide = () => {
      if (document.hidden) cancel();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") cancel();
    };
    document.addEventListener("visibilitychange", hide);
    document.addEventListener("keydown", escape);
    window.addEventListener("pagehide", cancel);
    window.addEventListener("chalk-expired", cancel);
    return () => {
      session.current?.abort();
      session.current = null;
      document.removeEventListener("visibilitychange", hide);
      document.removeEventListener("keydown", escape);
      window.removeEventListener("pagehide", cancel);
      window.removeEventListener("chalk-expired", cancel);
    };
  }, [cancel]);
  async function start() {
    if (session.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    session.current = controller;
    setError("");
    setReview(false);
    setPhase("permission");
    setElapsed(0);
    try {
      const audio = await recordVoice(
        signal,
        (finish) => {
          stop.current = finish;
          setPhase("recording");
        },
        setElapsed,
      );
      if (signal.aborted) return;
      stop.current = null;
      setPhase("transcribing");
      const { transcript } = await transcribe(audio, language, signal);
      if (signal.aborted) return;
      if (transcript?.trim()) {
        setReview(true);
        onTranscript(transcript.trim());
      } else setError("No speech was detected. Your draft is unchanged.");
    } catch (e) {
      if (!signal.aborted) setError(message(e));
    } finally {
      if (session.current === controller) {
        session.current = null;
        stop.current = null;
        setPhase("idle");
      }
    }
  }
  return {
    active: phase !== "idle",
    phase,
    elapsed,
    error,
    review,
    cancel,
    start,
    stop: () => stop.current?.(),
  };
}

export function Dictation({
  input,
  disabled,
  language,
}: {
  input: ReturnType<typeof useDictation>;
  disabled: boolean;
  language: string;
}) {
  if (!input.active)
    return (
      <button
        type="button"
        disabled={disabled}
        onClick={() => void input.start()}
        aria-label="Start voice input"
        title={`Speak in ${language}. Send up to ${voiceLimit}s to Sarvam for transcription.`}
        className="flex size-11 items-center justify-center rounded-full border border-border text-foreground hover:bg-accent disabled:opacity-50"
      >
        <Mic size={18} aria-hidden="true" />
      </button>
    );
  const recording = input.phase === "recording";
  return (
    <div className="flex w-full flex-wrap items-center gap-1.5 text-xs">
      <div className="mr-auto pl-1">
        <div role="status" className="flex items-center gap-2 font-medium">
          {recording ? (
            <span className="size-2 rounded-full bg-destructive" />
          ) : (
            <Loader2 size={14} className="animate-spin" />
          )}
          {recording
            ? `Listening in ${language}`
            : input.phase === "permission"
              ? "Waiting for microphone…"
              : "Transcribing with Sarvam…"}
        </div>
        {recording && (
          <p className="pt-1 text-muted-foreground tabular-nums">
            0:{String(input.elapsed).padStart(2, "0")} / 0:{voiceLimit} ·
            Auto-sends to Sarvam at {voiceLimit}s
          </p>
        )}
      </div>
      <button
        type="button"
        aria-label="Cancel voice input"
        title="Cancel voice input"
        className="flex size-11 items-center justify-center rounded-full hover:bg-accent"
        onClick={input.cancel}
      >
        <X size={17} aria-hidden="true" />
      </button>
      {recording && (
        <button
          type="button"
          className="flex min-h-11 items-center gap-2 rounded-full bg-primary px-4 font-medium text-primary-foreground hover:bg-primary/90"
          onClick={input.stop}
        >
          <Square size={12} fill="currentColor" aria-hidden="true" />
          Stop and transcribe
        </button>
      )}
    </div>
  );
}
