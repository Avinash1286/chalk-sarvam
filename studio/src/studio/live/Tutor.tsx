import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, Square, PenLine, Mic, MicOff, Volume2 } from "lucide-react";
import { LiveSound } from "./sound";
import { echo, listen } from "./listen";
import type { Cue } from "./moment";
import { Board } from "./Board";
import type { LiveStep } from "./types";
import { illustrate, stream, type Exchange } from "./turn";
import "./tutor.css";

export function Tutor({
  jobId,
  cue,
  onBusy,
}: {
  jobId: string;
  cue: Cue;
  onBusy: (active: boolean) => void;
}) {
  const current = useRef<AbortController | null>(null);
  const [draft, setDraft] = useState("");
  const [question, setQuestion] = useState("");
  const [previous, setPrevious] = useState<Exchange[]>([]);
  const [steps, setSteps] = useState<LiveStep[]>([]);
  const [index, select] = useState(0);
  const [progress, setProgress] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const section = useRef<HTMLElement>(null);
  const [sound] = useState(() => new LiveSound());
  const [spoken, setSpoken] = useState(false);
  const [mic, setMic] = useState<"off" | "connecting" | "listening">("off");
  const closeMic = useRef<(() => void) | null>(null);
  const recent = useRef({ text: "", until: 0 });
  const [notice, notify] = useState("");
  const sendVoice = useRef<(text: string) => void>(() => {});
  const interrupted = useRef<Exchange | null>(null);
  useEffect(() => {
    sendVoice.current = (text) => void ask(text, true);
  });
  useEffect(() => {
    onBusy(busy || mic !== "off");
  }, [busy, mic, onBusy]);

  async function conversation() {
    if (closeMic.current) {
      closeMic.current();
      return;
    }
    if (mic !== "off") return;
    notify("");
    setMic("connecting");
    try {
      await sound.unlock();
      if (!section.current || document.hidden) {
        setMic("off");
        return;
      }
      setSpoken(true);
      closeMic.current = listen(
        sound,
        jobId,
        cue.atMs,
        (text, final) => {
          if (
            performance.now() < recent.current.until &&
            echo(text, recent.current.text)
          )
            return;
          if (!text.trim()) return;
          if (current.current) cancel();
          setDraft(text.slice(0, 600));
          if (final && text.length <= 600) sendVoice.current(text);
        },
        (reason) => {
          closeMic.current = null;
          setMic("off");
          notify(reason);
        },
        () => setMic("listening"),
      );
    } catch {
      setMic("off");
      notify("Allow voice access or type a question.");
    }
  }

  function cancel() {
    current.current?.abort();
    sound.stop();
    recent.current.until = Math.min(
      recent.current.until,
      performance.now() + 800,
    );
    current.current = null;
    setBusy(false);
  }
  useLayoutEffect(() => {
    const hide = () => {
      if (document.hidden) closeMic.current?.();
      if (document.hidden && current.current) {
        cancel();
        setMessage("Stopped while you were away.");
      }
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      current.current?.abort();
      closeMic.current?.();
      sound.close();
    };
  }, []);

  async function ask(input: string, withSound = spoken) {
    const text = input.trim();
    if (!text || current.current) return;
    const turn = new AbortController();
    const { signal } = turn;
    current.current = turn;
    setQuestion(text);
    setDraft("");
    setBusy(true);
    notify("");
    setSteps([]);
    select(0);
    setProgress(0);
    setMessage("Preparing the board…");
    const received: LiveStep[] = [];
    const history = interrupted.current
      ? [...previous, interrupted.current].slice(-4)
      : previous;
    interrupted.current = {
      question: text,
      answer: "[Interrupted before the first step]",
    };
    try {
      if (withSound) {
        try {
          await sound.unlock();
        } catch {
          withSound = false;
          notify("Sound is unavailable. Showing text.");
        }
      }
      if (signal.aborted) return;
      for await (const event of stream(
        jobId,
        {
          question: text,
          previous: history,
          atMs: cue.atMs,
          spoken: withSound,
        },
        signal,
      )) {
        if (signal.aborted) return;
        if (event.type === "step") {
          const active = received.length;
          received.push(event.step);
          interrupted.current = {
            question: text,
            answer: received.map((s) => s.say).join(" ") + " [interrupted]",
          };
          setSteps([...received]);
          select(active);
          setProgress(0);
          setMessage("");
          if (!active)
            requestAnimationFrame(() =>
              section.current?.scrollIntoView({ block: "nearest" }),
            );
          if (withSound && event.pcm) {
            recent.current = { text: event.step.say, until: Infinity };
            try {
              await sound.play(event.pcm, setProgress);
            } catch {
              notify("Audio unavailable. Following the text.");
              if (!signal.aborted)
                await illustrate(event.step, signal, setProgress);
            } finally {
              if (!signal.aborted)
                recent.current.until = performance.now() + 1000;
            }
          } else {
            if (withSound) notify("Audio unavailable. Following the text.");
            await illustrate(event.step, signal, setProgress);
          }
        }
        if (event.type === "done") {
          interrupted.current = null;
          setPrevious(
            [
              ...history,
              { question: text, answer: received.map((s) => s.say).join(" ") },
            ].slice(-4),
          );
        }
      }
    } catch {
      if (!signal.aborted) {
        setMessage(
          received.length
            ? "The answer stopped early. You can ask a follow-up."
            : "Chalk couldn’t reach the tutor. Your video is still paused.",
        );
        if (!received.length) setDraft(text);
      }
    } finally {
      if (current.current === turn) cancel();
    }
  }

  const step = steps[index];
  return (
    <section className="chalk-tutor" ref={section} aria-label="Live tutor">
      <div className="moment-row">
        <PenLine size={16} />
        <strong>Ask Chalk</strong>
        {previous.length > 0 && (
          <details>
            <summary>Recent questions</summary>
            {previous.map((item, i) => (
              <div key={i}>
                <b dir="auto">{item.question}</b>
                <p dir="auto">{item.answer}</p>
              </div>
            ))}
          </details>
        )}
      </div>
      {question && (
        <p dir="auto" className="chalk-question">
          {question}
        </p>
      )}
      {step && (
        <>
          <Board
            steps={steps}
            index={index}
            progress={progress}
            lang={cue.language}
          />
          <div className="chalk-steps" role="group" aria-label="Drawing steps">
            {steps.map((s, i) => (
              <button
                key={i}
                type="button"
                disabled={busy}
                aria-pressed={i === index}
                onClick={() => {
                  select(i);
                  setProgress(1);
                }}
              >
                {i + 1} · {s.heading}
              </button>
            ))}
          </div>
          <p className="chalk-answer" lang={cue.language} aria-live="polite">
            {step.say}
          </p>
        </>
      )}
      {message && <p role="status">{message}</p>}
      <div className="moment-row">
        <button
          type="button"
          onClick={() => void conversation()}
          aria-pressed={mic !== "off"}
          disabled={!spoken && busy}
        >
          {mic === "off" ? (
            <>
              <Mic size={16} /> Start voice
            </>
          ) : (
            <>
              <MicOff size={16} />{" "}
              {mic === "connecting" ? "Connecting…" : "Stop listening"}
            </>
          )}
        </button>
        <button
          type="button"
          aria-pressed={spoken}
          disabled={busy || mic !== "off"}
          onClick={() => setSpoken(!spoken)}
        >
          <Volume2 size={16} /> Spoken replies {spoken ? "on" : "off"}
        </button>
      </div>
      <small>
        {mic === "listening"
          ? "Listening. Speak to interrupt, or stop listening to mute your mic."
          : "Voice mode sends speech to Sarvam and asks each question automatically."}
      </small>
      {notice && <p role="status">{notice}</p>}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void ask(draft);
        }}
      >
        <input
          type="text"
          aria-label="Ask about this moment"
          placeholder={
            previous.length ? "Ask a follow-up…" : "What’s happening here?"
          }
          maxLength={600}
          value={draft}
          readOnly={mic !== "off"}
          onChange={(e) => setDraft(e.target.value)}
        />
        {busy ? (
          <button
            type="button"
            aria-label="Stop answer"
            onClick={() => {
              cancel();
              setMessage("Answer stopped.");
            }}
          >
            <Square size={15} />
          </button>
        ) : (
          <button
            type="submit"
            className="moment-primary"
            aria-label="Ask Chalk"
            disabled={!draft.trim() || mic !== "off"}
          >
            <ArrowUp size={18} />
          </button>
        )}
      </form>
    </section>
  );
}
