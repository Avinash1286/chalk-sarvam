import { useEffect, useRef, useState } from "react";
import { ArrowUp, Square, PenLine } from "lucide-react";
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

  function cancel() {
    current.current?.abort();
    current.current = null;
    setBusy(false);
    onBusy(false);
  }
  useEffect(() => {
    const hide = () => {
      if (document.hidden && current.current) {
        cancel();
        setMessage("Stopped while you were away.");
      }
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      current.current?.abort();
    };
  }, []);

  async function ask(input: string) {
    const text = input.trim();
    if (!text || current.current) return;
    const turn = new AbortController();
    const { signal } = turn;
    current.current = turn;
    setQuestion(text);
    setDraft("");
    setBusy(true);
    onBusy(true);
    setSteps([]);
    select(0);
    setProgress(0);
    setMessage("Preparing the board…");
    const received: LiveStep[] = [];
    try {
      for await (const event of stream(
        jobId,
        { question: text, previous, atMs: cue.atMs },
        signal,
      )) {
        if (signal.aborted) return;
        if (event.type === "step") {
          const active = received.length;
          received.push(event.step);
          setSteps([...received]);
          select(active);
          setProgress(0);
          setMessage("");
          if (!active)
            requestAnimationFrame(() =>
              section.current?.scrollIntoView({ block: "nearest" }),
            );
          await illustrate(event.step, signal, setProgress);
        }
        if (event.type === "done") {
          setPrevious(
            [
              ...previous,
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
            disabled={!draft.trim()}
          >
            <ArrowUp size={18} />
          </button>
        )}
      </form>
    </section>
  );
}
