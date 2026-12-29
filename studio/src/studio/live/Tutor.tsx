import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Square,
  Mic,
  RotateCcw,
  Keyboard,
  PenLine,
} from "lucide-react";
import type { LiveSound } from "./sound";
import { teachPrompt } from "./teachPrompt";
import { listen } from "./listen";
import type { Cue } from "./moment";
import { LiveBoard as Board, prepareBoard } from "./LiveBoard";
import type { LiveStep } from "./types";
import { TeachFeedback } from "./TeachFeedback";
import {
  dictation,
  resultFor,
  type Feedback,
  type LessonLine,
  type TeachBackResult,
} from "./teachBack";
import { answerNotes, illustrate, startOutline, stream } from "./turn";
import type { LessonSession } from "./lesson";
import "./tutor.css";

export function Tutor({
  teachBack,
  session,
  jobId,
  cue,
  sound,
}: {
  teachBack: {
    onResult?: (result: TeachBackResult) => void;
    replay: (source: LessonLine) => void;
  };
  session: LessonSession;
  jobId: string;
  cue: Cue;
  sound: LiveSound;
  video: HTMLVideoElement;
}) {
  const current = useRef<AbortController | null>(null);
  const [draft, setDraft] = useState("");
  const [feedback, setFeedback] = useState<Feedback>();
  const explanation = useRef<HTMLTextAreaElement>(null);
  const [question, setQuestion] = useState("");
  const [consulted, setConsulted] = useState("");
  const [typing, setTyping] = useState(false);
  const [steps, setSteps] = useState<LiveStep[]>([]);
  const [index, select] = useState(0);
  const [progress, setProgress] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const section = useRef<HTMLElement>(null);
  const phrases = useRef<(string | undefined)[]>([]);
  const language = cue.language;
  const [mic, setMic] = useState<
    "off" | "connecting" | "listening" | "finishing"
  >("off");
  const closeMic = useRef<ReturnType<typeof listen> | null>(null);
  const dictated = useRef("");
  const [notice, notify] = useState("");
  useLayoutEffect(() => {
    if (typing) explanation.current?.focus();
  }, [typing]);

  async function finishTeaching() {
    const recording = closeMic.current;
    if (!recording || mic !== "listening") return;
    setMic("finishing");
    const complete = await recording.finish();
    if (!section.current || document.hidden) return;
    const text = dictated.current.trim();
    if (complete && text && text.length <= 600) {
      void assess(text);
    } else {
      setTyping(true);
      notify(
        text
          ? "Check the transcript before sending."
          : "I didn’t catch that. Try again or type your explanation.",
      );
    }
  }

  async function startTeaching() {
    if (closeMic.current) {
      closeMic.current();
      return;
    }
    if (mic !== "off") return;
    if (current.current) cancel();
    notify("");
    setMessage("");
    setMic("connecting");
    setTyping(false);
    setFeedback(undefined);
    setSteps([]);
    dictated.current = draft;
    try {
      await sound.unlock();
      if (!section.current || document.hidden) {
        setMic("off");
        return;
      }
      const append = dictation(draft);
      closeMic.current = listen(
        sound,
        jobId,
        cue.atMs,
        language,
        (text, _final, id) => {
          dictated.current = append(id, text);
          setDraft(dictated.current);
        },
        (reason) => {
          closeMic.current = null;
          setMic("off");
          if (!section.current) return;
          if (reason || document.hidden) setTyping(true);
          notify(reason);
        },
        () => setMic("listening"),
      );
    } catch {
      setMic("off");
      setTyping(true);
      notify("Voice is unavailable. You can still type.");
    }
  }

  function cancel() {
    current.current?.abort();
    sound.stop();
    // A replay can be stopped before its first animation frame. Keep the
    // selected, already received step legible without advancing to a new one.
    setProgress(1);
    current.current = null;
    setBusy(false);
  }
  useLayoutEffect(() => {
    const hide = () => {
      if (document.hidden) closeMic.current?.();
      if (document.hidden && current.current) {
        cancel();
        setTyping(true);
        setMessage("Stopped while you were away.");
      }
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      current.current?.abort();
      closeMic.current?.();
      sound.stop();
    };
  }, [sound]);

  // Opening the board is a pause. Leave audio and the microphone untouched
  // until the learner sends text or starts voice.
  useEffect(() => {
    void prepareBoard();
  }, []);

  async function present(
    step: LiveStep,
    pcm: string | undefined,
    withSound: boolean,
    signal: AbortSignal,
    drawn = 0,
  ) {
    setProgress(drawn);
    const advance = (fraction: number) => {
      if (!signal.aborted) setProgress(drawn + (1 - drawn) * fraction);
    };
    if (withSound && pcm) {
      try {
        await sound.play(pcm, advance);
        return;
      } catch {
        if (signal.aborted) return;
      }
    }
    if (withSound) notify("Audio unavailable. Following the text.");
    await illustrate(step, signal, advance);
  }
  async function replayStep() {
    if (current.current || !steps[index]) return;
    const turn = new AbortController();
    current.current = turn;
    setBusy(true);
    try {
      const pcm = phrases.current[index];
      if (pcm) await sound.unlock().catch(() => {});
      if (!turn.signal.aborted)
        await present(steps[index], pcm, !!pcm, turn.signal);
    } finally {
      if (current.current === turn) cancel();
    }
  }
  async function assess(input: string) {
    let withSound = true;
    const text = input.trim();
    if (!text || text.length > 600 || current.current) return;
    const turn = new AbortController();
    const { signal } = turn;
    current.current = turn;
    setFeedback(undefined);
    setTyping(false);
    setSteps([]);
    setBusy(true);
    notify("");
    setMessage("Checking your explanation against the lesson…");
    const waiting = window.setTimeout(() => {
      if (!signal.aborted)
        setMessage(
          "Still waiting for Chalk. Your place in the lesson is saved.",
        );
    }, 4500);
    let finishOutline: (() => number) | undefined;
    const received: LiveStep[] = [];
    try {
      try {
        await sound.unlock();
      } catch {
        if (signal.aborted) return;
        withSound = false;
        notify("Sound is unavailable. Showing text.");
      }
      if (signal.aborted) return;
      for await (const event of stream(
        jobId,
        {
          question: text,
          previous: [],
          memory: [],
          level: "auto",
          intent: "teach_back",
          atMs: cue.atMs,
          spoken: withSound,
          language,
        },
        signal,
      )) {
        if (signal.aborted) return;
        if (event.type === "step") {
          const active = received.length;
          if (active === 0) {
            window.clearTimeout(waiting);
            setQuestion(text);
            setFeedback(undefined);
            setConsulted("");
            phrases.current = [];
          }
          received.push(event.step);
          setSteps([...received]);
          phrases.current.push(event.pcm);
          select(active);
          setProgress(0);
          setMessage("");

          if (event.audioPending) {
            if (!active) finishOutline = startOutline(signal, setProgress);
          } else await present(event.step, event.pcm, withSound, signal);
        }
        if (event.type === "audio") {
          const lead = finishOutline?.() ?? 0;
          finishOutline = undefined;
          const active = received.length - 1;
          phrases.current[active] = event.pcm;
          await present(received[active], event.pcm, withSound, signal, lead);
        }
        if (event.type === "done") {
          setConsulted(answerNotes(event));
          if (!event.feedback) throw new Error("Incomplete assessment");
          const attempt = (session.attempts ?? 0) + 1;
          session.attempts = attempt;
          setFeedback(event.feedback);
          setDraft("");
          teachBack.onResult?.(resultFor(jobId, attempt, event.feedback));
        }
      }
    } catch {
      if (!signal.aborted) {
        setMessage(
          "Chalk couldn’t finish checking the lesson. Your answer is here to try again.",
        );
        setTyping(true);
        if (!received.length) setDraft((d) => d || text);
        else setProgress(1);
      }
    } finally {
      window.clearTimeout(waiting);
      finishOutline?.();
      if (current.current === turn) cancel();
    }
  }

  const step = steps[index];
  const listening = mic === "listening";
  const inVoice = mic !== "off";
  const stop = busy && (
    <button
      type="button"
      className="tutor-stop"
      aria-label="Stop answer"
      onClick={() => {
        cancel();
        if (!feedback) setTyping(true);
        setMessage("Answer stopped.");
      }}
    >
      <Square size={13} fill="currentColor" /> Stop
    </button>
  );
  const drawing = (
    <div className="drawing">
      {step ? (
        <>
          <Board
            steps={steps}
            index={index}
            progress={progress}
            lang={language}
          />
          <div className="chalk-steps" role="group" aria-label="Drawing steps">
            {steps.map((s, i) => (
              <button
                key={i}
                type="button"
                disabled={busy}
                aria-pressed={i === index}
                title={s.heading}
                aria-label={`${i + 1} · ${s.heading}`}
                onClick={() => {
                  select(i);
                  setProgress(1);
                }}
              >
                {i + 1}
              </button>
            ))}
            <strong lang={language} dir="auto">
              {step.heading}
            </strong>
            {busy ? (
              stop
            ) : (
              <button
                type="button"
                aria-label="Replay this step"
                title="Replay this step"
                disabled={inVoice}
                onClick={() => void replayStep()}
              >
                <RotateCcw size={15} />
              </button>
            )}
          </div>
          <p
            className="chalk-answer"
            lang={language}
            dir="auto"
            aria-live="polite"
          >
            {step.say}
          </p>
        </>
      ) : (
        <div className="chalk-live-board drawing-wait">
          <PenLine size={26} />
          <p role="status">{message}</p>
          {stop}
        </div>
      )}
      {step && message && <small role="status">{message}</small>}
      {consulted && <small role="status">{consulted}</small>}
    </div>
  );

  const checking = !!step || busy;
  return (
    <section
      className="chalk-tutor teach"
      ref={section}
      aria-label="Teach back"
    >
      {!checking && (
        <h3 lang={language} dir="auto">
          {teachPrompt(cue)}
        </h3>
      )}
      {checking && drawing}
      {feedback && (
        <TeachFeedback
          feedback={feedback}
          attempt={session.attempts!}
          language={language}
          lessonLanguage={cue.language}
          replay={teachBack.replay}
          disabled={busy || inVoice}
          revise={() => {
            setDraft(question);
            setTyping(true);
            setSteps([]);
            setFeedback(undefined);
            setMessage("");
          }}
        />
      )}
      {!busy && !feedback && (
        <>
          {message && !step && <p role="status">{message}</p>}
          {inVoice ? (
            <div className="teach-voice">
              <p role="status" lang={draft ? language : "en"} dir="auto">
                {draft ||
                  (mic === "connecting"
                    ? "Connecting your microphone…"
                    : "Listening…")}
              </p>
              <button
                type="button"
                className="voice-primary"
                disabled={mic === "finishing"}
                onClick={() => {
                  if (listening) void finishTeaching();
                  else closeMic.current?.();
                }}
              >
                <Square size={14} fill="currentColor" />
                {listening
                  ? "Finish explaining"
                  : mic === "finishing"
                    ? "Finishing…"
                    : "Cancel"}
              </button>
            </div>
          ) : typing ? (
            <form
              className="teach-form"
              onSubmit={(e) => {
                e.preventDefault();
                void assess(draft);
              }}
            >
              <textarea
                ref={explanation}
                aria-label="Your explanation"
                rows={4}
                dir="auto"
                placeholder="In my own words…"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
              />
              {draft.length > 600 && (
                <small role="alert">
                  Shorten your explanation by {draft.length - 600} characters.
                </small>
              )}
              <div className="moment-row">
                <button
                  type="button"
                  aria-label="Start explaining"
                  title="Start explaining"
                  onClick={() => void startTeaching()}
                >
                  <Mic size={17} />
                </button>
                <button
                  type="submit"
                  className="moment-primary"
                  disabled={!draft.trim() || draft.length > 600}
                >
                  Check my explanation <ArrowUp size={16} />
                </button>
              </div>
            </form>
          ) : (
            <div className="teach-start">
              <button
                type="button"
                className="voice-primary"
                onClick={() => void startTeaching()}
              >
                <Mic size={19} /> Start explaining
              </button>
              <button
                type="button"
                className="typing-link"
                onClick={() => setTyping(true)}
              >
                <Keyboard size={16} /> Type instead
              </button>
            </div>
          )}
        </>
      )}
      {notice && <p role="status">{notice}</p>}
      {!checking && (
        <small>
          Voice uses Sarvam.{" "}
          {cue.hasNotes && "Feedback can use passages from your PDF."}
        </small>
      )}
    </section>
  );
}
