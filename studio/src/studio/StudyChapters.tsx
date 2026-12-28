import { useEffect, useRef, useState } from "react";
import { ListTree, Play } from "lucide-react";
import { ApiError, request, type VideoJob } from "./api";
import {
  attachNotes,
  restoreNotes,
  type Study,
  type StudyNotes,
} from "./study";
import type { DocumentText } from "./NoteConcepts";
import { chapters, chooseChapter } from "./studyPractice";

type Props = { jobs: VideoJob[]; onChange: (item: StudyNotes) => void };

export function StudyChapters({
  item,
  jobs,
  onOpen,
  onChange,
  current,
}: Props & {
  item: StudyNotes;
  onOpen: (id: string) => void;
  current?: string;
}) {
  const parts = chapters(item, jobs);
  const ready = parts.filter((p) => p.lesson).length;
  const chosen = item.selection;
  const selected = parts.find(
    (p) =>
      !chosen.first &&
      !chosen.last &&
      p.ids.length === chosen.concepts.length &&
      p.ids.every((id) => chosen.concepts.includes(id)),
  );
  const next = parts.find((p) => !p.lesson);
  return (
    <details
      name="study-filters"
      className="mt-1 scroll-my-3 rounded-lg border bg-card"
      onToggle={(e) => {
        if (e.currentTarget.open)
          e.currentTarget.scrollIntoView({ block: "nearest" });
      }}
    >
      <summary className="cursor-pointer px-3 py-2.5 font-medium">
        Study by chapter{" "}
        <span className="ml-1 font-normal text-muted-foreground">
          {selected ? "Chapter " + selected.number + " · " : ""}
          {ready} of {parts.length} covered
        </span>
      </summary>
      <div className="max-h-56 overflow-y-auto border-t px-3 py-2">
        <p className="mb-2 leading-relaxed text-muted-foreground">
          Choose a chapter to replace page filters with its concepts. Review
          your settings before generating.
        </p>
        {next && next !== selected && (
          <button
            className="min-h-9 font-medium underline underline-offset-4"
            type="button"
            onClick={() => onChange(chooseChapter(item, next))}
          >
            Continue with chapter {next.number}
          </button>
        )}
        <ol className="divide-y">
          {parts.map((part) => (
            <li
              key={part.number}
              className="flex flex-wrap items-center justify-between gap-2 py-1.5"
            >
              <button
                type="button"
                className="min-h-10 min-w-[min(100%,10rem)] flex-1 rounded-lg px-2 py-1.5 text-left leading-relaxed wrap-anywhere hover:bg-muted aria-pressed:bg-amber-100"
                aria-pressed={part === selected}
                aria-label={
                  "Choose chapter " + part.number + " · " + part.title
                }
                onClick={() => onChange(chooseChapter(item, part))}
              >
                <strong>Chapter {part.number}</strong> · <bdi>{part.title}</bdi>
              </button>
              {part.lesson &&
                (current === part.lesson ? (
                  <span>Current lesson</span>
                ) : (
                  <button
                    type="button"
                    onClick={() => onOpen(part.lesson!)}
                    className="inline-flex min-h-9 items-center gap-1 rounded-lg border px-2"
                    aria-label={"Open lesson for chapter " + part.number}
                  >
                    <Play size={14} aria-hidden />
                    Open lesson
                  </button>
                ))}
            </li>
          ))}
        </ol>
      </div>
    </details>
  );
}

export function ContinueNotes({
  study,
  jobs,
  onChange,
  disabled,
}: Props & { study: Study; disabled: boolean }) {
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState("");
  const active = useRef(false);
  useEffect(() => {
    active.current = !disabled;
    return () => {
      active.current = false;
    };
  }, [disabled]);

  async function open() {
    if (disabled || waiting) return;
    setError("");
    setWaiting(true);
    try {
      const detail = await request<DocumentText>(
        "documents/" + encodeURIComponent(study.document),
      );
      if (!active.current) return;
      const notes = attachNotes(detail, restoreNotes(study)!, null);
      const next = chapters(notes, jobs).find((chapter) => !chapter.lesson);
      onChange(
        next
          ? chooseChapter(notes, next)
          : { ...notes, selection: { ...notes.selection, mode: "revision" } },
      );
    } catch (e) {
      setError(
        e instanceof ApiError && [404, 410].includes(e.status)
          ? "The original notes are no longer available."
          : "Couldn’t reopen your notes. Try again.",
      );
    } finally {
      setWaiting(false);
    }
  }
  return (
    <div className="px-1 text-xs">
      <button
        type="button"
        disabled={disabled || waiting}
        onClick={() => void open()}
        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-muted px-2.5 font-medium hover:bg-accent disabled:opacity-50"
      >
        <ListTree size={15} aria-hidden />
        {waiting ? "Opening notes…" : "Continue studying these notes"}
      </button>
      {error && (
        <p role="alert" className="mt-1 text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
