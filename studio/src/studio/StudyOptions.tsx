import { useRef } from "react";
import type { VideoJob } from "./api";
import { StudyChapters } from "./StudyChapters";
import {
  inRange,
  maxConcepts,
  modes,
  visibleConcepts,
  type Study,
  type StudyNotes,
} from "./study";

export function StudyOptions({
  item,
  jobs,
  current,
  onOpen,
  locked,
  issue,
  onChange,
  onReview,
}: {
  item: StudyNotes;
  jobs: VideoJob[];
  current?: string;
  onOpen: (id: string) => void;
  locked: boolean;
  issue?: string;
  onChange: (item: StudyNotes) => void;
  onReview: () => void;
}) {
  const { selection, concepts, pages, status } = item;
  const lastPage = useRef<HTMLInputElement>(null);
  if (status !== "ready" || !concepts.length) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-1 px-3 text-xs">
        <p role="status" className="text-muted-foreground">
          {pages === 0
            ? "Reopen these notes to check the source."
            : status === "failed"
              ? "Analysis didn’t finish. Review the document before continuing."
              : status === "idle"
                ? "Analyze these notes before generating a lesson."
                : "Finding key concepts in your notes…"}
        </p>
        <button
          type="button"
          className="min-h-9 font-medium underline underline-offset-4"
          disabled={locked}
          onClick={onReview}
        >
          Review key concepts
        </button>
      </div>
    );
  }
  function change(update: Partial<Study>) {
    onChange({ ...item, selection: { ...selection, ...update } });
  }
  const picked = selection.concepts;
  const options = visibleConcepts(item);
  const filtered =
    selection.first !== undefined || selection.last !== undefined;
  return (
    <fieldset disabled={locked} className="min-w-0 px-1 py-1 text-xs">
      <legend className="sr-only">Lesson from notes</legend>
      <div className="flex flex-wrap items-center gap-2">
        <label className="wb-pill">
          <select
            aria-label="Study mode"
            value={selection.mode}
            onChange={(e) => change({ mode: e.target.value as Study["mode"] })}
          >
            {Object.entries(modes).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div className="flex items-center gap-1.5">
          Pages
          {(["first", "last"] as const).map((field) => (
            <label key={field} className="flex items-center gap-1.5">
              {field === "last" && "to"}
              <input
                ref={field === "last" ? lastPage : undefined}
                type="number"
                aria-label={field === "first" ? "First page" : "Last page"}
                inputMode="numeric"
                enterKeyHint={field === "first" ? "next" : "done"}
                onKeyDown={(event) => {
                  // Enter in a page filter must never submit a paid lesson.
                  if (event.key !== "Enter") return;
                  event.preventDefault();
                  if (event.nativeEvent.isComposing) return;
                  if (field === "first") lastPage.current?.select();
                  else event.currentTarget.blur();
                }}
                min={1}
                max={pages}
                placeholder={String(field === "first" ? 1 : pages)}
                value={selection[field] ?? ""}
                onChange={(e) =>
                  change({
                    [field]: e.target.value
                      ? e.target.valueAsNumber
                      : undefined,
                  })
                }
                className="min-h-9 w-16 rounded-lg border bg-card px-2 text-center tabular-nums"
              />
            </label>
          ))}
          {filtered && (
            <button
              type="button"
              className="min-h-9 px-1 font-medium underline underline-offset-4"
              onClick={() => change({ first: undefined, last: undefined })}
            >
              All pages
            </button>
          )}
        </div>
      </div>
      <details
        name="study-filters"
        className="mt-1 scroll-my-3 rounded-lg border bg-card"
        onToggle={(e) => {
          if (e.currentTarget.open)
            e.currentTarget.scrollIntoView({ block: "nearest" });
        }}
      >
        <summary className="cursor-pointer px-3 py-2.5 font-medium">
          Choose concepts{" "}
          <span className="ml-1 font-normal text-muted-foreground">
            {picked.length ? picked.length + " selected" : "Recommended"}
          </span>
        </summary>
        <div className="flex flex-wrap items-center justify-between gap-x-2 border-t px-3 text-muted-foreground">
          {options.length > maxConcepts && (
            <span className="py-1.5">
              {picked.length === maxConcepts
                ? "Limit reached. Uncheck one to choose another."
                : "Choose up to " +
                  maxConcepts +
                  " of " +
                  options.length +
                  " concepts."}
            </span>
          )}
          {picked.length > 0 && (
            <button
              type="button"
              className="min-h-8 text-foreground underline underline-offset-4"
              onClick={() => change({ concepts: [] })}
            >
              Restore recommended
            </button>
          )}
        </div>
        <div className="max-h-44 overflow-y-auto px-2">
          {options.map((c) => {
            const checked = picked.includes(c.id);
            const matches = inRange(item, c);
            return (
              <label
                key={c.id}
                className="flex min-h-10 cursor-pointer items-center gap-2 rounded-lg px-1 py-1.5 hover:bg-muted has-disabled:opacity-50"
              >
                <input
                  type="checkbox"
                  aria-label={c.title}
                  className="size-4 shrink-0 accent-primary"
                  checked={checked}
                  disabled={
                    !checked && (!matches || picked.length >= maxConcepts)
                  }
                  onChange={() =>
                    change({
                      concepts: checked
                        ? picked.filter((id) => id !== c.id)
                        : [...picked, c.id],
                    })
                  }
                />
                <span dir="auto" className="min-w-0 flex-1 wrap-anywhere">
                  {c.title}
                </span>
                <span
                  className={
                    "max-w-1/3 text-right wrap-anywhere " +
                    (matches ? "text-muted-foreground" : "text-destructive")
                  }
                >
                  p. {c.pages.join(", ")}
                  {!matches && <span className="block">Outside range</span>}
                </span>
              </label>
            );
          })}
        </div>
      </details>
      <StudyChapters
        item={item}
        jobs={jobs}
        onChange={onChange}
        onOpen={onOpen}
        current={current}
      />
      {issue && (
        <p role="alert" className="mt-1 text-destructive">
          {issue}
        </p>
      )}
    </fieldset>
  );
}
