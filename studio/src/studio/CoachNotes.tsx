import { FileText, X } from "lucide-react";
import { useEffect, useEffectEvent, useState } from "react";
import { request } from "./api";
import type { Notes } from "./Notes";
import type { Concept } from "./NoteConcepts";
import { PdfPage } from "./PdfPage";
import { clock } from "./live/moment";

export type CoachEvidence = {
  pages: number;
  totalConcepts: number;
  concepts: Concept[];
  lessons: { title: string; atMs: number; concepts: string[] }[];
};

type Props = {
  value: string;
  onChange: (id: string) => void;
  evidence?: CoachEvidence;
  disabled?: boolean;
};

const pill =
  "inline-flex min-h-10 items-center gap-2 rounded-xl border px-3 text-sm hover:bg-muted disabled:opacity-50";

export function CoachNotes({ value, onChange, evidence, disabled }: Props) {
  const [files, setFiles] = useState<Notes[]>([]);
  const [picking, setPicking] = useState(false);
  const clearRemoved = useEffectEvent((id: string) => {
    if (value === id) onChange("");
  });
  useEffect(() => {
    let active = true;
    const removed = new Set<string>();
    function forget(event: Event) {
      const id = (event as CustomEvent<string>).detail;
      removed.add(id);
      setFiles((previous) => previous.filter((file) => file.id !== id));
      clearRemoved(id);
    }
    window.addEventListener("chalk-document-removed", forget);
    void request<(Notes & { status?: string })[]>("documents")
      .then((rows) => {
        if (!active) return;
        const available = rows.filter(
          (doc) => doc.status === "ready" && !removed.has(doc.id),
        );
        setFiles(available);
      })
      .catch(() => {
        /* The coach still works without attachments. */
      });
    return () => {
      active = false;
      window.removeEventListener("chalk-document-removed", forget);
    };
  }, []);
  const file = files.find((doc) => doc.id === value);
  if (!files.length) return null;
  if (file)
    return (
      <div className="rounded-xl border p-3 text-sm space-y-2">
        <div className="flex items-center gap-2">
          <FileText size={16} aria-hidden />
          <span className="min-w-0 truncate font-medium">{file.title}</span>
          <button
            type="button"
            disabled={disabled}
            className="ml-auto rounded-full p-2 hover:bg-muted"
            aria-label="Remove notes from coach"
            onClick={() => onChange("")}
          >
            <X size={16} />
          </button>
        </div>
        <p className="text-xs text-muted-foreground">
          While attached, Sarvam receives relevant concept summaries and page
          references when you ask. Each question is a separate conversation.
          Replies stay on this screen until you leave.
        </p>
        <Evidence key={file.id} documentId={file.id} evidence={evidence} />
      </div>
    );
  return (
    <div className="space-y-2">
      <button
        type="button"
        disabled={disabled}
        aria-expanded={picking}
        className={pill}
        onClick={() => setPicking(!picking)}
      >
        <FileText size={15} aria-hidden />
        Use my notes
      </button>
      {picking && (
        <div className="max-h-48 overflow-y-auto space-y-1">
          <p className="text-xs text-muted-foreground">
            Attach an analysed PDF to share relevant summaries and page
            references with Sarvam when you ask.
          </p>
          {files.map((doc) => (
            <button
              type="button"
              key={doc.id}
              disabled={disabled}
              className={pill + " w-full text-left"}
              onClick={() => {
                onChange(doc.id);
                setPicking(false);
              }}
            >
              <span className="min-w-0 truncate">{doc.title}</span>
              <span className="ml-auto shrink-0 text-xs text-muted-foreground">
                {doc.pages} {doc.pages === 1 ? "page" : "pages"}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Evidence({
  documentId,
  evidence,
}: {
  documentId: string;
  evidence?: CoachEvidence;
}) {
  const [outline, setOutline] = useState<CoachEvidence>();
  const [page, showPage] = useState<number>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    showPage(undefined);
    if (!evidence)
      void request<CoachEvidence>(
        "coach/notes/" + encodeURIComponent(documentId),
      )
        .then((data) => {
          if (active) setOutline(data);
        })
        .catch(() => {
          if (active) setFailed(true);
        });
    return () => {
      active = false;
    };
  }, [documentId, evidence]);
  const data = evidence ?? outline;
  if (!data)
    return failed ? (
      <p role="alert">
        These notes are unavailable. Remove the attachment and try again.
      </p>
    ) : (
      <p role="status">Reading saved outline…</p>
    );
  if (!data.concepts.length)
    return (
      <p role="status">
        No saved concept covers that selection. Try a wider page range.
      </p>
    );
  return (
    <>
      <details>
        <summary className="cursor-pointer py-1 text-xs font-medium">
          {evidence ? "Sources for your question" : "Preview outline"} ·{" "}
          {data.concepts.length} of {data.totalConcepts} concepts
        </summary>
        <ol className="space-y-2 pt-2">
          {data.concepts.map((c) => (
            <li key={c.id}>
              <p className="font-medium">{c.title}</p>
              <p className="text-muted-foreground">{c.summary}</p>
              <div className="flex flex-wrap gap-1">
                {c.pages.map((n) => (
                  <button
                    type="button"
                    key={n}
                    aria-pressed={n === page}
                    className="min-h-9 rounded-lg px-2 text-xs underline underline-offset-2 hover:bg-muted aria-pressed:bg-muted"
                    onClick={() => showPage(page === n ? undefined : n)}
                  >
                    Page {n}
                  </button>
                ))}
              </div>
            </li>
          ))}
        </ol>
        {data.lessons.map((lesson, i) => (
          <p key={i} className="text-xs text-muted-foreground">
            Revisit {lesson.title} at {clock(lesson.atMs / 1000)}
          </p>
        ))}
      </details>
      {page !== undefined && (
        <div className="space-y-1">
          <button
            type="button"
            className={pill}
            onClick={() => showPage(undefined)}
          >
            Close page {page}
            <X size={14} />
          </button>
          <PdfPage id={documentId} number={page} />
        </div>
      )}
    </>
  );
}
