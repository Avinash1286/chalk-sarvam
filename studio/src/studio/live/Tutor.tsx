import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, Square, PenLine, Mic, MicOff, Volume2 } from "lucide-react";
import { LiveSound } from "./sound";
import { echo, listen } from "./listen";
import type { Cue, Region } from "./moment";
import { Board } from "./Board";
import type { LiveStep } from "./types";
import { illustrate, stream, type Exchange } from "./turn";
import {
  historyAt,
  remember,
  prompts,
  type Level,
  type LessonSession,
} from "./lesson";
import "./tutor.css";

export function Tutor({
  session,
  jobId,
  cue,
  onBusy,
  selected,
}: {
  session: LessonSession;
  jobId: string;
  cue: Cue;
  onBusy: (active: boolean) => void;
  selected?: Region;
}) {
  const current = useRef<AbortController | null>(null);
  const [draft, setDraft] = useState("");
  const [question, setQuestion] = useState("");
  const [level, setLevel] = useState(session.level);
  const [previous, setPrevious] = useState(
    () => historyAt(session, cue.atMs).previous,
  );
  const inputRef = useRef<HTMLInputElement>(null);
  function suggest(text: string) {
    setDraft(text);
    inputRef.current?.focus();
  }
  const [steps, setSteps] = useState<LiveStep[]>([]);
  const [index, select] = useState(0);
  const [progress, setProgress] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const section = useRef<HTMLElement>(null);
  const [sound] = useState(() => new LiveSound());
  const [spoken, setSpoken] = useState(false);
  const phrases = useRef<(string | undefined)[]>([]);
  const [language, setLanguage] = useState(session.language ?? cue.language);
  const [answerLanguage, answeredIn] = useState(cue.language);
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
        language,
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

  async function present(
    step: LiveStep,
    pcm: string | undefined,
    withSound: boolean,
    signal: AbortSignal,
  ) {
    setProgress(0);
    if (withSound && pcm) {
      recent.current = { text: step.say, until: Infinity };
      try {
        await sound.play(pcm, setProgress);
        return;
      } catch {
        if (signal.aborted) return;
      } finally {
        if (!signal.aborted) recent.current.until = performance.now() + 1000;
      }
    }
    if (withSound) notify("Audio unavailable. Following the text.");
    await illustrate(step, signal, setProgress);
  }
  async function replayStep() {
    if (current.current || !steps[index]) return;
    const turn = new AbortController();
    current.current = turn;
    setBusy(true);
    try {
      const pcm = phrases.current[index];
      if (spoken && pcm) await sound.unlock().catch(() => {});
      if (!turn.signal.aborted)
        await present(steps[index], pcm, spoken && !!pcm, turn.signal);
    } finally {
      if (current.current === turn) cancel();
    }
  }
  async function ask(input: string, withSound = spoken) {
    const text = input.trim();
    if (!text || current.current) return;
    const turn = new AbortController();
    const { signal } = turn;
    current.current = turn;
    answeredIn(language);
    setQuestion(text);
    setDraft("");
    setBusy(true);
    notify("");
    setSteps([]);
    phrases.current = [];
    select(0);
    setProgress(0);
    setMessage("Preparing the board…");
    const received: LiveStep[] = [];
    const history = historyAt(session, cue.atMs, interrupted.current);
    const intent =
      (Object.keys(prompts) as (keyof typeof prompts)[]).find(
        (key) => prompts[key][1] === text,
      ) ?? "ask";
    const pending = interrupted.current;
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
          ...history,
          level,
          intent,
          atMs: cue.atMs,
          spoken: withSound,
          language,
          region: selected?.id,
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
          phrases.current.push(event.pcm);
          select(active);
          setProgress(0);
          setMessage("");
          if (!active)
            requestAnimationFrame(() =>
              section.current?.scrollIntoView({ block: "nearest" }),
            );
          await present(event.step, event.pcm, withSound, signal);
        }
        if (event.type === "done") {
          interrupted.current = null;
          if (pending) remember(session, { ...pending, atMs: cue.atMs });
          remember(session, {
            question: text,
            answer: received.map((s) => s.say).join(" "),
            atMs: cue.atMs,
          });
          setPrevious(historyAt(session, cue.atMs).previous);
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
            <button
              type="button"
              disabled={busy || mic !== "off"}
              onClick={() => {
                session.notes = [];
                interrupted.current = null;
                setPrevious([]);
              }}
            >
              Forget questions
            </button>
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
            lang={answerLanguage}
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
          <p className="chalk-answer" lang={answerLanguage} aria-live="polite">
            {step.say}
          </p>
          <div className="moment-row">
            <button
              type="button"
              className="chalk-chip"
              disabled={busy}
              onClick={() => void replayStep()}
            >
              Replay this step
            </button>
            <button
              type="button"
              className="chalk-chip"
              disabled={busy || mic !== "off"}
              onClick={() =>
                suggest(
                  "Could you explain this step in more detail? “" +
                    step.say +
                    "”",
                )
              }
            >
              Ask about step {index + 1}
            </button>
          </div>
        </>
      )}
      {message && <p role="status">{message}</p>}
      <div className="tutor-options">
        <label className="chalk-language">
          Explanation level
          <select
            disabled={busy || mic !== "off"}
            value={level}
            onChange={(e) => {
              session.level = e.target.value as Level;
              setLevel(session.level);
            }}
          >
            <option value="beginner">Beginner</option>
            <option value="intermediate">Intermediate</option>
            <option value="advanced">Advanced</option>
          </select>
        </label>
        {cue.tutorLanguages && (
          <label className="chalk-language">
            Ask and answer in
            <select
              value={language}
              onChange={(e) => {
                session.language = e.target.value;
                setLanguage(e.target.value);
              }}
              disabled={busy || mic !== "off"}
            >
              {Object.entries(cue.tutorLanguages).map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {!busy && mic === "off" && (
        <div className="moment-row">
          {selected && (
            <button
              type="button"
              className="chalk-chip"
              onClick={() => suggest("What does this part do?")}
            >
              Explain this part
            </button>
          )}
          {step && language !== answerLanguage && (
            <button
              type="button"
              className="chalk-chip"
              onClick={() =>
                suggest("Explain the previous answer in the new language.")
              }
            >
              Explain in {cue.tutorLanguages?.[language]}
            </button>
          )}
          {(step || previous.length > 0) &&
            Object.values(prompts).map(([label, text]) => (
              <button
                key={label}
                type="button"
                className="chalk-chip"
                onClick={() => suggest(text)}
              >
                {label}
              </button>
            ))}
        </div>
      )}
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
          ref={inputRef}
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
