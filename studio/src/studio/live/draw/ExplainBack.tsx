import {
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type Ref,
} from "react";
import type { Cue } from "../moment";
import type { LessonSession } from "../lesson";
import { resultFor, type Feedback, type TeachBackResult } from "../teachBack";
import { teachPrompt } from "../teachPrompt";
import { answerNotes, stream } from "../turn";
import { explainIntent } from "./explainIntent";
import "./explainBack.css";

export type ExplainHandle = {
  respond: (text: string, spoken?: boolean) => boolean;
};
type Props = {
  jobId: string;
  cue: Cue;
  visible: boolean;
  explainRef: Ref<ExplainHandle>;
  onClose: () => void;
  onExplain: (question: string) => void;
  onRevise: (text: string) => void;
  session?: LessonSession;
  onResult?: (result: TeachBackResult) => void;
};

// Keep the teacher's diagram in place. Assessment uses only the student's
// answer and the recorded lesson, never the tutor's private conversation.
export function ExplainBack({
  jobId,
  cue,
  visible,
  explainRef,
  onClose,
  onExplain,
  onRevise,
  session,
  onResult,
}: Props) {
  const [answer, setAnswer] = useState("");
  const transcript = useRef("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>();
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  const heading = teachPrompt(cue);
  const focus =
    feedback?.misconception || feedback?.omission || feedback?.strength;

  function write(text: string) {
    transcript.current = text;
    setAnswer(text);
    setError("");
  }
  function stop() {
    active.current?.abort();
    active.current = null;
  }
  function reset() {
    stop();
    setBusy(false);
    setFeedback(undefined);
    setNotes("");
    write("");
  }
  useLayoutEffect(() => {
    reset();
    if (!visible) return;
    function hidden() {
      if (!document.hidden || !active.current) return;
      stop();
      setBusy(false);
      setError("Checking stopped. Your explanation is still here.");
    }
    document.addEventListener("visibilitychange", hidden);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      stop();
    };
  }, [jobId, cue.atMs, visible]);

  async function check(text: string) {
    if (!visible || active.current) return;
    write(text);
    if (!text) return setError("Explain the idea in your own words first.");
    if (Array.from(text).length > 600) {
      setError("Edit your explanation to fit 600 characters.");
      return;
    }
    const request = new AbortController();
    active.current = request;
    setBusy(true);
    try {
      for await (const event of stream(
        jobId,
        {
          question: text,
          previous: [],
          memory: [],
          level: "auto",
          intent: "teach_back",
          atMs: cue.atMs,
          spoken: false,
          language: cue.language,
        },
        request.signal,
      )) {
        if (request.signal.aborted) return;
        if (event.type !== "done" || !event.feedback) continue;
        const attempt = (session?.attempts ?? 0) + 1;
        if (session) session.attempts = attempt;
        setFeedback(event.feedback);
        setNotes(answerNotes(event));
        onResult?.(resultFor(jobId, attempt, event.feedback));
      }
    } catch {
      if (!request.signal.aborted)
        setError("Chalk couldn’t check that yet. Your answer is still here.");
    } finally {
      if (active.current === request) {
        active.current = null;
        setBusy(false);
      }
    }
  }
  function close() {
    stop();
    onClose();
  }
  function explain() {
    const topic = focus || cue.phrase || heading;
    close();
    onExplain(
      "Draw a simple example to help me understand this part of the lesson. " +
        topic,
    );
  }
  function revise() {
    const text = transcript.current;
    reset();
    onRevise(text);
  }
  useImperativeHandle(explainRef, () => ({
    respond(text, spoken = false) {
      if (!visible) return false;
      switch (explainIntent(text)) {
        case "close":
          close();
          return true;
        case "restart":
          reset();
          return true;
        case "explain":
          explain();
          return true;
        case "check":
          if (feedback) close();
          else void check(transcript.current);
          return true;
      }
      if (feedback || active.current) {
        // Once assessed, an ordinary follow-up belongs to the drawing tutor.
        close();
        return false;
      }
      const combined = [transcript.current, text.trim()]
        .filter(Boolean)
        .join(" ");
      if (spoken) write(combined);
      else void check(combined);
      return true;
    },
  }));
  if (!visible) return null;
  return (
    <section aria-label="Teach back" className="dl-teach">
      <div aria-live="polite" className="dl-teach-body">
        {feedback ? (
          <>
            <p dir="auto" lang={cue.language}>
              {focus}
            </p>
            <details>
              <summary>Lesson evidence</summary>
              <blockquote lang={cue.language} dir="auto">
                {feedback.source.text}
              </blockquote>
              {feedback.strength && feedback.strength !== focus && (
                <p lang={cue.language} dir="auto">
                  {feedback.strength}
                </p>
              )}
              <p lang={cue.language} dir="auto">
                {feedback.retry}
              </p>
              {notes && <small>{notes}</small>}
            </details>
          </>
        ) : busy ? (
          <p>Checking your explanation…</p>
        ) : (
          <>
            <p lang={cue.language} dir="auto">
              {heading}
            </p>
            {answer && (
              <p className="dl-teach-transcript" dir="auto">
                {answer}
              </p>
            )}
            {error ? (
              <small role="alert">{error}</small>
            ) : (
              answer && <small>Say “I’m done” when you’ve finished.</small>
            )}
          </>
        )}
      </div>
      <div className="dl-teach-actions">
        {feedback ? (
          <button type="button" onClick={explain}>
            Show me
          </button>
        ) : answer && !busy ? (
          <button type="button" onClick={() => void check(answer)}>
            Check answer
          </button>
        ) : null}
        {answer && !busy && (
          <button type="button" onClick={revise}>
            {feedback ? "Revise" : "Edit answer"}
          </button>
        )}
        <button type="button" onClick={close}>
          {busy ? "Cancel" : feedback ? "Done" : "Skip"}
        </button>
      </div>
    </section>
  );
}
