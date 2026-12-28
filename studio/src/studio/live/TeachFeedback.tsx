import { Play, PenLine } from "lucide-react";
import { clock } from "./moment";
import type { Feedback, LessonLine } from "./teachBack";

export function TeachFeedback({
  feedback,
  attempt,
  language,
  lessonLanguage,
  replay,
  revise,
  disabled,
}: {
  feedback: Feedback;
  attempt: number;
  language: string;
  lessonLanguage: string;
  replay: (source: LessonLine) => void;
  revise: () => void;
  disabled: boolean;
}) {
  const { strength, misconception, omission, source, retry } = feedback;
  return (
    <section
      className="grid gap-3"
      aria-label="Teach-back feedback"
      aria-live="polite"
    >
      <strong>Feedback on attempt {attempt}</strong>
      <dl className="grid gap-2">
        {[
          ["What you got right", strength, "border-emerald-500"],
          ["What to correct", misconception, "border-amber-500"],
          ["What to add", omission, "border-blue-500"],
        ].map(
          ([label, text, border]) =>
            text && (
              <div
                key={label}
                className={"rounded-md border-l-4 bg-muted px-3 py-2 " + border}
              >
                <dt className="text-xs font-semibold">{label}</dt>
                <dd lang={language} dir="auto">
                  {text}
                </dd>
              </div>
            ),
        )}
      </dl>
      <figure>
        <figcaption className="text-xs text-muted-foreground">
          From scene {source.scene}
        </figcaption>
        <blockquote lang={lessonLanguage} dir="auto">
          {source.text}
        </blockquote>
      </figure>
      <div className="moment-row">
        <button
          type="button"
          disabled={disabled}
          onClick={() => replay(source)}
        >
          <Play size={15} /> Replay at {clock(source.atMs / 1000)}
        </button>
        <button type="button" disabled={disabled} onClick={revise}>
          <PenLine size={15} /> Revise my answer
        </button>
      </div>
      <p lang={language} dir="auto">
        {retry}
      </p>
    </section>
  );
}
