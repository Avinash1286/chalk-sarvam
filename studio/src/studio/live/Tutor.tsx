import { useId, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, Square, PenLine, Mic, MicOff, Volume2 } from "lucide-react";
import { LiveSound } from "./sound";
import { echo, listen } from "./listen";
import type { Cue, Region } from "./moment";
import { Board } from "./Board";
import type { LiveStep } from "./types";
import { TeachFeedback } from "./TeachFeedback";
import {
  dictation,
  resultFor,
  type Feedback,
  type LessonLine,
  type TeachBackResult,
} from "./teachBack";
import { answerNotes, illustrate, stream, type Exchange } from "./turn";
import {
  historyAt,
  remember,
  prompts,
  type Level,
  type LessonSession,
} from "./lesson";
import { Prediction } from "./Prediction";
import "./tutor.css";

export function Tutor({
  teachBack,
  session,
  jobId,
  cue,
  onBusy,
  selected,
}: {
  teachBack?: {
    onResult?: (result: TeachBackResult) => void;
    replay: (source: LessonLine) => void;
  };
  session: LessonSession;
  jobId: string;
  cue: Cue;
  onBusy: (active: boolean) => void;
  selected?: Region;
}) {
  const current = useRef<AbortController | null>(null);
  const [draft, setDraft] = useState("");
  const [feedback, setFeedback] = useState<Feedback>();
  const explanation = useRef<HTMLTextAreaElement>(null);
  const [question, setQuestion] = useState("");
  const [consulted, setConsulted] = useState("");
  const noteHint = useId();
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
  const [spoken, setSpoken] = useState(Boolean(teachBack));
  const phrases = useRef<(string | undefined)[]>([]);
  const [language, setLanguage] = useState(session.language ?? cue.language);
  const [microphoneLanguage, setMicrophoneLanguage] = useState(
    session.microphoneLanguage ?? "",
  );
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
      if (!teachBack) setSpoken(true);
      const append = teachBack && dictation(draft);
      closeMic.current = listen(
        sound,
        jobId,
        cue.atMs,
        microphoneLanguage || language,
        (text, final, id) => {
          if (append) {
            setDraft(append(id, text));
            return;
          }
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
    // A replay can be stopped before its first animation frame. Keep the
    // selected, already received step legible without advancing to a new one.
    setProgress(1);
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
    drawn = 0,
  ) {
    setProgress(drawn);
    const advance = (fraction: number) => {
      if (!signal.aborted) setProgress(drawn + (1 - drawn) * fraction);
    };
    if (withSound && pcm) {
      recent.current = { text: step.say, until: Infinity };
      try {
        await sound.play(pcm, advance);
        return;
      } catch {
        if (signal.aborted) return;
      } finally {
        if (!signal.aborted) recent.current.until = performance.now() + 1000;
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
    // Keep the last drawing and its replay audio until a replacement step arrives.
    if (!teachBack) setDraft("");
    setBusy(true);
    notify("");
    setMessage(
      teachBack
        ? "Checking your explanation against the lesson…"
        : "Preparing the board…",
    );
    const waiting = window.setTimeout(() => {
      if (!signal.aborted)
        setMessage(
          "Still waiting for Chalk. Your place in the lesson is saved.",
        );
    }, 4500);
    let lead = 0,
      frame = 0;
    function startOutline() {
      const began = performance.now();
      function tick(now: number) {
        if (signal.aborted) return;
        // Only start the outline. Finish on the audio clock without restarting it.
        lead = Math.min(0.08, Math.max(0, now - began) / 5000);
        setProgress(lead);
        if (lead < 0.08) frame = requestAnimationFrame(tick);
      }
      frame = requestAnimationFrame(tick);
    }
    const received: LiveStep[] = [];
    const history = teachBack
      ? {previous:[],memory:[]}
      : historyAt(session, cue.atMs, interrupted.current);
    const intent = teachBack
      ? "teach_back"
      : ((Object.keys(prompts) as (keyof typeof prompts)[]).find(
          (key) => prompts[key][1] === text,
        ) ?? "ask");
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
          questionLanguage: microphoneLanguage || undefined,
          region: selected?.id,
        },
        signal,
      )) {
        if (signal.aborted) return;
        if (event.type === "step") {
          const active = received.length;
          if (active === 0) {
            window.clearTimeout(waiting);
            answeredIn(language);
            setQuestion(text);
            setFeedback(undefined);
            setConsulted("");
            phrases.current = [];
          }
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
          if (event.audioPending) {
            if (!active) startOutline();
          } else await present(event.step, event.pcm, withSound, signal);
        }
        if (event.type === "audio") {
          cancelAnimationFrame(frame);
          const active = received.length - 1;
          phrases.current[active] = event.pcm;
          await present(received[active], event.pcm, withSound, signal, lead);
          lead = 0;
        }
        if (event.type === "done") {
          setConsulted(answerNotes(event));
          interrupted.current = null;
          if (teachBack && event.feedback) {
            const attempt = (session.attempts ?? 0) + 1;
            session.attempts = attempt;
            setFeedback(event.feedback);
            setDraft("");
            teachBack.onResult?.(resultFor(jobId, attempt, event.feedback));
            continue;
          }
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
          teachBack
            ? "Chalk couldn’t finish checking the lesson. Your answer is here to try again."
            : received.length
              ? "The answer stopped early. You can ask a follow-up."
              : "Chalk couldn’t reach the tutor. Your video is still paused.",
        );
        if (!received.length) {
          interrupted.current = pending;
          setDraft((d) => d || text);
        } else setProgress(1);
      }
    } finally {
      window.clearTimeout(waiting);
      cancelAnimationFrame(frame);
      if (current.current === turn) cancel();
    }
  }

  const step = steps[index];
  return (
    <section
      className="chalk-tutor"
      ref={section}
      aria-label={teachBack ? "Teach back" : "Live tutor"}
    >
      <div className="moment-row">
        <PenLine size={16} />
        <strong>{teachBack ? "Your turn to teach" : "Ask Chalk"}</strong>
        {!teachBack && previous.length > 0 && (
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
          {consulted && (
            <p
              role="status"
              className="rounded-lg bg-muted px-3 py-2 text-xs leading-relaxed"
            >
              {consulted}
            </p>
          )}
          <div className="moment-row">
            <button
              type="button"
              className="chalk-chip"
              disabled={busy || (!!teachBack && mic !== "off")}
              onClick={() => void replayStep()}
            >
              Replay this step
            </button>
            {!teachBack && (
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
            )}
          </div>
        </>
      )}
      {teachBack && feedback && (
        <TeachFeedback
          feedback={feedback}
          attempt={session.attempts!}
          language={answerLanguage}
          lessonLanguage={cue.language}
          replay={teachBack.replay}
          disabled={busy || mic !== "off"}
          revise={() => {
            if (!draft.trim()) setDraft(question);
            explanation.current?.focus();
          }}
        />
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
            Answer in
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
        {cue.tutorLanguages && (
          <label className="chalk-language">
            Speak to Chalk in
            <select
              value={microphoneLanguage}
              onChange={(e) => {
                session.microphoneLanguage = e.target.value;
                setMicrophoneLanguage(e.target.value);
              }}
              disabled={busy || mic !== "off"}
            >
              <option value="">Same as answer</option>
              {Object.entries(cue.tutorLanguages).map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {!teachBack && !busy && mic === "off" && selected && !draft.trim() && (
        <Prediction key={selected.id} ask={(text) => void ask(text)} />
      )}
      {!teachBack && !busy && mic === "off" && (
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
          disabled={busy && (Boolean(teachBack) || !spoken)}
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
        {teachBack
          ? mic === "listening"
            ? "Listening. Pause after your last sentence, then stop listening to edit your answer."
            : "Type or dictate in your own words. Sarvam transcribes your speech. Check the text before sending."
          : mic === "listening"
            ? "Listening. Speak to interrupt, or stop listening to mute your mic."
            : "Voice mode sends speech to Sarvam and asks each question automatically."}
      </small>
      {notice && <p role="status">{notice}</p>}
      {cue.hasNotes && (
        <p
          id={noteHint}
          className="rounded-lg border-l-4 border-amber-400 bg-muted px-3 py-2 text-sm"
        >
          {teachBack ? (
            "Chalk can send relevant passages from your PDF to Sarvam to check your explanation."
          ) : (
            <>
              Ask about your PDF by page number or key term. Try “How does page
              1 connect to this drawing?” Chalk can send relevant passages to
              Sarvam to answer.
            </>
          )}
        </p>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (mic !== "off" || draft.length > 600) return;
          void ask(draft);
        }}
      >
        {teachBack ? (
          <textarea
            ref={explanation}
            aria-label="Your explanation"
            aria-describedby={cue.hasNotes ? noteHint : undefined}
            placeholder={
              feedback
                ? "Try again in your own words…"
                : "I would explain it like this…"
            }
            className="w-full min-w-0 resize-y p-2 text-base outline-none"
            rows={4}
            dir="auto"
            value={draft}
            readOnly={busy || mic !== "off"}
            onChange={(e) => setDraft(e.target.value)}
          />
        ) : (
          <input
            type="text"
            ref={inputRef}
            aria-label="Ask about this moment"
            aria-describedby={cue.hasNotes ? noteHint : undefined}
            placeholder={
              previous.length ? "Ask a follow-up…" : "What’s happening here?"
            }
            maxLength={600}
            value={draft}
            readOnly={mic !== "off"}
            onChange={(e) => setDraft(e.target.value)}
          />
        )}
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
            aria-label={teachBack ? "Check my explanation" : "Ask Chalk"}
            disabled={!draft.trim() || draft.length > 600 || mic !== "off"}
          >
            <ArrowUp size={18} />
          </button>
        )}
      </form>
      {teachBack && (
        <small role="status">
          {draft.length > 600
            ? "Shorten your explanation by " +
              (draft.length - 600) +
              " characters before sending."
            : draft.length + "/600 · Send for feedback and a drawing"}
        </small>
      )}
    </section>
  );
}
