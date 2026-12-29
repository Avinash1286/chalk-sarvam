import { useEffect, useRef, useState } from "react";
import { ArrowUp, BookOpenCheck, Square, Trash2 } from "lucide-react";
import { request, type Config } from "./api";
import { Dictation, useDictation } from "./Dictation";
import { voiceLimit } from "./voice";
import { CoachNotes, type CoachEvidence } from "./CoachNotes";
import { Briefing } from "./Briefing";
import { CoachPlan, type Plan } from "./CoachPlan";
import { StudyGoal, type Goal } from "./StudyGoal";

type Action =
  | Plan
  | { kind: "draft"; topic: string; language: string }
  | {
      kind: "watch" | "ask" | "teach";
      job: string;
      atMs: number;
      title: string;
    }
  | { kind: "path"; path: string; title: string };
export type CoachLanguage = Pick<Config["languages"][number], "code" | "name">;
type Props = {
  draftLesson?: (topic: string, language: string) => void;
  voiceLanguage?: CoachLanguage;
  tutorEnabled?: boolean;
  openLesson: (job: string, atMs: number, mode?: "ask" | "teach") => void;
  openPath: (id: string | null) => void;
};
type Message = { role: "user" | "assistant"; text: string };
type State = {
  canCreate?: boolean;
  hasSession?: boolean;
  enabled: boolean;
  history: Message[];
  profile?: Goal | null;
};

async function stream(
  message: string,
  signal: AbortSignal,
  onText: (text: string, replace?: boolean) => void,
  onAction: (action: Action) => void,
  documentId: string,
  onNotes: (data: CoachEvidence) => void,
  notice: (message: string) => void,
) {
  const now = new Date();
  const today = new Date(now.getTime() - now.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 10);
  const response = await fetch("/v1/coach/turn", {
    method: "POST",
    credentials: "same-origin",
    redirect: "error",
    signal,
    headers: {
      "Content-Type": "application/json",
      "X-Chalk-Request": "studio-v1",
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify({
      message,
      today,
      documentId: documentId || undefined,
    }),
  });
  if (response.status === 409) {
    notice(
      "Another coach request may still be finishing. Check My learning before sending again.",
    );
    throw Error();
  }
  if (!response.ok || !response.body) throw Error();
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) throw Error();
      const lines = (buffer + chunk.value).split("\n");
      buffer = lines.pop()!;
      for (const line of lines) {
        const event = JSON.parse(line);
        if (event.type === "notes") onNotes(event.evidence);
        if (event.type === "notice") notice(event.text);
        if (event.type === "text" || event.type === "replace")
          onText(event.text, event.type === "replace");
        if (event.type === "action") onAction(event);
        if (event.type === "done") return;
        if (event.type === "error") throw Error();
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export function Coach({
  draftLesson,
  voiceLanguage,
  openLesson,
  openPath,
  tutorEnabled,
}: Props) {
  const [resetCount, setResetCount] = useState(0);
  const [documentId, setDocumentId] = useState("");
  const [evidence, setEvidence] = useState<CoachEvidence>();
  const [actions, offer] = useState<Action[]>([]);
  const [state, show] = useState<State>();
  const [message, setMessage] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const microphone = useDictation(voiceLanguage?.code ?? "", (text) => {
    setMessage(
      (draft) => draft + (draft && !/\s$/.test(draft) ? " " : "") + text,
    );
    requestAnimationFrame(() => field.current?.focus());
  });
  const tooLong = message.trim().length > 1200;
  const [partial, update] = useState("");
  const [busy, working] = useState(false);
  const [error, report] = useState("");
  const running = useRef<AbortController | null>(null);
  useEffect(() => {
    let active = true;
    void request<State>("coach")
      .then((value) => {
        if (active) show(value);
      })
      .catch(() => {});
    return () => {
      active = false;
      running.current?.abort();
    };
  }, []);
  if (!state?.enabled) return null;
  const history = state.history;
  async function send() {
    const text = message.trim();
    if (!text || running.current || busy || microphone.active || tooLong)
      return;
    microphone.cancel();
    const controller = (running.current = new AbortController());
    working(true);
    report("");
    update("");
    offer([]);
    let answer = "";
    setEvidence(undefined);
    try {
      await stream(
        text,
        controller.signal,
        (delta, replace) => {
          answer = replace ? delta : answer + delta;
          update(answer);
        },
        (action) => offer((prev) => [...prev, action]),
        documentId,
        setEvidence,
        report,
      );
      show({
        enabled: true,
        hasSession: true,
        profile: state?.profile,
        canCreate: state?.canCreate,
        history: [
          ...history.slice(-14),
          { role: "user", text },
          { role: "assistant", text: answer },
        ],
      });
      setMessage("");
    } catch {
      report(
        (previous) =>
          previous ||
          (controller.signal.aborted
            ? "Stopped."
            : "The coach couldn’t finish. Your saved lessons are still available."),
      );
    } finally {
      running.current = null;
      working(false);
      update("");
    }
  }
  async function reset() {
    if (
      busy ||
      microphone.active ||
      !confirm(
        "Clear this conversation and study goal, and stop daily review? Your lessons and revision cards will stay.",
      )
    )
      return;
    working(true);
    report("");
    try {
      microphone.cancel();
      await request("coach", "DELETE");
      setResetCount((n) => n + 1);
      setDocumentId("");
      setEvidence(undefined);
      offer([]);
      show({ enabled: true, history: [], canCreate: state?.canCreate });
      setMessage("");
    } catch {
      report("Couldn’t confirm deletion. Please try again.");
    } finally {
      working(false);
    }
  }
  return (
    <section
      aria-label="Learning coach"
      className="rounded-2xl border bg-card p-4 sm:p-5 space-y-3"
    >
      <header className="flex items-center gap-2">
        <BookOpenCheck size={19} />
        <h2 className="font-semibold">Learning coach</h2>
        {(history.length > 0 || state.profile || state.hasSession || error) && (
          <button
            type="button"
            className="ml-auto rounded-xl p-2 hover:bg-muted"
            aria-label="Reset coach"
            title="Reset coach"
            onClick={reset}
            disabled={busy || microphone.active}
          >
            <Trash2 size={16} />
          </button>
        )}
      </header>
      {!busy && (
        <StudyGoal
          value={state.profile}
          onChange={(profile) => show({ ...state, profile })}
        />
      )}
      {history.length > 2 && (
        <details>
          <summary className="text-xs text-muted-foreground cursor-pointer">
            Earlier messages
          </summary>
          {history.slice(0, -2).map((m, i) => (
            <p key={i} className="py-1 text-sm whitespace-pre-wrap">
              <strong>{m.role === "user" ? "You" : "Chalk"} </strong>
              {m.text}
            </p>
          ))}
        </details>
      )}
      {history.slice(-2).map((m, i) => (
        <p
          key={i}
          className={
            "text-sm leading-relaxed whitespace-pre-wrap " +
            (m.role === "user" ? "text-muted-foreground" : "")
          }
        >
          {m.text}
        </p>
      ))}
      {!busy &&
        actions.map((act, i) =>
          act.kind === "draft" ? (
            state.canCreate &&
            draftLesson &&
            !documentId && (
              <div key={i} className="rounded-xl border p-3 text-sm space-y-2">
                <p lang={act.language} dir="auto">
                  {act.topic}
                </p>
                <button
                  type="button"
                  disabled={microphone.active}
                  onClick={() => draftLesson(act.topic, act.language)}
                  className="rounded-xl bg-primary px-3 py-2 text-primary-foreground"
                >
                  Edit lesson draft
                </button>
                <p className="text-xs text-muted-foreground">
                  You can review the topic and settings before generating.
                </p>
              </div>
            )
          ) : act.kind === "plan" ? (
            <CoachPlan
              key={i}
              plan={act}
              openPath={openPath}
              openLesson={openLesson}
              canCreate={!!state.canCreate}
              onGoal={(profile) => show({ ...state, profile })}
            />
          ) : (
            <button
              className="rounded-xl border px-4 py-2 text-sm font-medium hover:bg-muted mr-2"
              key={i}
              type="button"
              onClick={() =>
                act.kind === "path"
                  ? openPath(act.path)
                  : openLesson(
                      act.job,
                      act.atMs,
                      tutorEnabled && act.kind !== "watch"
                        ? act.kind
                        : undefined,
                    )
              }
            >
              {tutorEnabled && act.kind === "ask"
                ? "Ask about this moment"
                : tutorEnabled && act.kind === "teach"
                  ? "Teach this back"
                  : (act.kind === "path" ? "Open path" : "Watch") +
                    " · " +
                    act.title}
            </button>
          ),
        )}
      {busy && (
        <p role="status" className="text-sm whitespace-pre-wrap">
          {partial || "One moment…"}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      <CoachNotes
        value={documentId}
        onChange={(id) => {
          setDocumentId(id);
          setEvidence(undefined);
        }}
        disabled={busy}
        evidence={evidence}
      />
      <div className="flex flex-wrap items-end gap-2 rounded-2xl border p-2">
        <textarea
          ref={field}
          className="flex-1 min-w-0 resize-none bg-transparent px-2 py-1 text-sm outline-none focus-visible:ring-1 rounded-lg"
          rows={2}
          maxLength={1200}
          aria-invalid={tooLong}
          disabled={busy || microphone.active}
          value={message}
          aria-label="Ask your learning coach"
          placeholder="What would you like to learn, and how much time do you have?"
          onChange={(e) => {
            if (microphone.error || microphone.review) microphone.cancel();
            setMessage(e.target.value);
          }}
          onKeyDown={(e) => {
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              void send();
            }
          }}
        />
        {state.canCreate && voiceLanguage && !busy && (
          <Dictation
            input={microphone}
            language={voiceLanguage.name}
            disabled={tooLong}
          />
        )}
        {busy ? (
          <button
            type="button"
            aria-label="Stop coach"
            className="rounded-full border p-3"
            onClick={() => running.current?.abort()}
          >
            <Square size={16} />
          </button>
        ) : (
          !microphone.active && (
            <button
              type="button"
              aria-label="Send to coach"
              disabled={!message.trim() || tooLong}
              onClick={send}
              className="rounded-full bg-primary text-primary-foreground p-3 disabled:opacity-40"
            >
              <ArrowUp size={18} />
            </button>
          )
        )}
      </div>
      {(tooLong || microphone.error) && (
        <p role="alert" className="text-xs text-destructive">
          {tooLong
            ? "Shorten your question to 1,200 characters before sending."
            : microphone.error}
        </p>
      )}
      {microphone.review && !tooLong && (
        <p role="status" className="text-xs text-muted-foreground">
          Review your transcript before sending.
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        {state.canCreate && voiceLanguage && (
          <>
            Sarvam transcribes up to {voiceLimit} seconds in{" "}
            {voiceLanguage.name}.{" "}
          </>
        )}
        Your question, goal and selected learning progress go to Sarvam. Check
        important answers against your course materials.
      </p>
      <Briefing key={resetCount} openLesson={openLesson} />
    </section>
  );
}
