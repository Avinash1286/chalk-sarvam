import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { listen } from "../listen";
import type { LiveSound } from "../sound";
import { makeTurnGate, type VoiceCallbacks } from "./turnGate";

type VoiceOptions = VoiceCallbacks & {
  sound: LiveSound;
  jobId: string;
  atMs: number;
  language: string;
  speaking: string;
};
type Session = {
  gate: ReturnType<typeof makeTurnGate>;
  close?: () => void;
};

export function useVoice(options: VoiceOptions) {
  const { sound, jobId, atMs, language, speaking } = options;
  const [state, setState] = useState<"off" | "connecting" | "listening">("off");
  const [partial, setPartial] = useState("");
  const active = useRef<Session | null>(null);
  const latest = useRef(options);
  useLayoutEffect(() => {
    latest.current = options;
  });
  useLayoutEffect(() => {
    active.current?.gate.setSpeaking(speaking);
  }, [speaking]);

  const stop = useCallback(() => {
    const session = active.current;
    active.current = null;
    session?.close?.();
    setState("off");
    setPartial("");
  }, []);

  useLayoutEffect(() => {
    const hidden = () => {
      if (document.hidden) stop();
    };
    window.addEventListener("pagehide", stop);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("pagehide", stop);
      document.removeEventListener("visibilitychange", hidden);
      stop();
    };
  }, [stop, sound, jobId, atMs, language]);

  async function start() {
    if (document.hidden || active.current) return;
    const gate = makeTurnGate(() => latest.current, setPartial, stop);
    gate.setSpeaking(speaking);
    const session: Session = { gate };
    active.current = session;
    setState("connecting");
    latest.current.onNotice("");
    function disconnected(reason: string) {
      if (active.current !== session) return;
      stop();
      if (reason) latest.current.onNotice(reason);
    }
    try {
      // Only a learner gesture may enable audio or open a metered session.
      await sound.unlock();
      if (active.current !== session) return;
      if (document.hidden) return stop();
      session.close = listen(
        sound,
        jobId,
        atMs,
        language,
        (text, final, id) => {
          if (active.current === session) gate.receive(text, final, id);
        },
        disconnected,
        () => {
          if (active.current === session) setState("listening");
        },
      );
    } catch {
      disconnected("Voice is unavailable. You can still type.");
    }
  }
  function toggle() {
    if (active.current) stop();
    else void start();
  }
  return { toggle, stop, state, partial };
}
