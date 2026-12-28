import { useState } from "react";
import type { LearningPath } from "./Paths";
export type KnowledgeCheck = {
  question: string;
  choices: string[];
  correct?: boolean;
  choice?: number;
  answer?: number;
  explanation?: string;
};
export type Answer = (
  index: number,
  kind: "diagnostic" | "practice",
  choice: number,
) => void;
const button =
  "text-left rounded-lg px-3 py-2 border bg-card text-sm hover:bg-accent disabled:opacity-60";
const panel = "my-4 rounded-xl border bg-muted/30 p-4 text-sm";
const link =
  "inline-block pt-2 text-sm font-medium underline underline-offset-4";
function Check({
  check,
  locked,
  submit,
}: {
  check: KnowledgeCheck;
  locked: boolean;
  submit: (option: number) => void;
}) {
  const options = [...check.choices, "I’m not sure"];
  return (
    <fieldset className="mt-3 space-y-2" disabled={locked}>
      <legend className="mb-2 font-medium">{check.question}</legend>
      {check.answer === undefined ? (
        <div className="grid gap-2">
          {options.map((option, i) => (
            <button
              className={button}
              key={i}
              onClick={() => submit(i === check.choices.length ? -1 : i)}
            >
              {option}
            </button>
          ))}
        </div>
      ) : (
        <div role="status">
          <p
            className={
              "mb-1 font-medium " +
              (check.correct ? "text-emerald-700" : "text-amber-800")
            }
          >
            {check.correct ? "Correct" : "Review this idea"}
          </p>
          {check.choice !== undefined &&
            check.choice >= 0 &&
            !check.correct && (
              <p className="text-muted-foreground">
                You chose {check.choices[check.choice]}
              </p>
            )}
          <p>
            <strong>{check.choices[check.answer]}</strong> · {check.explanation}
          </p>
        </div>
      )}
    </fieldset>
  );
}

type Shared = { path: LearningPath; locked: boolean; answer: Answer };
export function Placement({ path, locked, answer }: Shared) {
  const parts = path.chapters;
  const first = parts.findIndex(
    (c) =>
      c.diagnostic &&
      c.diagnostic.choice === undefined &&
      c.practice?.choice === undefined,
  );
  const [index, show] = useState<number | null>(null);
  if (!parts.some((c) => c.diagnostic)) return null;
  const answered = parts.filter((c) => c.diagnostic?.correct !== undefined);
  const after = parts.filter((c) => c.practice?.correct !== undefined);
  const i = index ?? first;
  const weak = parts.findIndex(
    (c) =>
      (c.practice?.correct ?? c.diagnostic?.correct) === false && !c.completed,
  );
  return (
    <aside className={panel} aria-label="Starting point">
      <h2 className="font-semibold">Find your starting point</h2>
      <p className="mt-1 text-muted-foreground">
        Try a prediction for each available chapter. Your answers guide new
        videos. You can study any chapter at any time.
      </p>
      {answered.length > 0 && (
        <p className="mt-2">
          Predictions · {answered.filter((c) => c.diagnostic?.correct).length}{" "}
          of {answered.length} correct
        </p>
      )}
      {after.length > 0 && (
        <p>
          Practice · {after.filter((c) => c.practice?.correct).length} of{" "}
          {after.length} correct
        </p>
      )}
      {index === null ? (
        first >= 0 && (
          <button className={button + " mt-3"} onClick={() => show(first)}>
            {answered.length ? "Continue check" : "Check what I know"}
          </button>
        )
      ) : (
        <>
          <p className="mt-4 text-xs text-muted-foreground">
            Chapter {i + 1} of {parts.length}
          </p>
          <Check
            key={index}
            check={parts[i].diagnostic!}
            locked={locked}
            submit={(choice) => answer(i, "diagnostic", choice)}
          />
          <div className="mt-3 flex gap-3">
            {parts[i].diagnostic?.choice !== undefined && first >= 0 && (
              <button className={button} onClick={() => show(first)}>
                Next question
              </button>
            )}
            <button className={button} onClick={() => show(null)}>
              Back to chapters
            </button>
          </div>
        </>
      )}
      {weak >= 0 && (
        <a className={link + " block"} href={"#chapter-" + weak}>
          Review first · {parts[weak].title}
        </a>
      )}
    </aside>
  );
}

export function ChapterChecks({
  path,
  locked,
  answer,
  index: i,
}: Shared & { index: number }) {
  const [expanded, set] = useState(false);
  const c = path.chapters[i];
  if (!c.diagnostic || !c.practice) return null;
  const known = c.practice.correct ?? c.diagnostic.correct;
  const prereq = path.chapters
    .slice(0, i)
    .findIndex(
      (part) =>
        !part.completed &&
        !(part.practice?.correct ?? part.diagnostic?.correct),
    );
  return (
    <>
      {known !== undefined && (
        <div className={panel}>
          {known ? (
            <p>
              {c.completed
                ? "You’ve covered this idea."
                : "You got this one right. Mark it complete to skip ahead, or try a challenge."}
            </p>
          ) : (
            <>
              <p>
                {c.jobId
                  ? "Revisit the lesson and try explaining it in your own words."
                  : "We’ll start with a concrete example and build up the idea."}
              </p>
              {prereq >= 0 && (
                <a className={link} href={"#chapter-" + prereq}>
                  Prerequisite · {path.chapters[prereq].title}
                </a>
              )}
            </>
          )}
          {c.diagnostic.answer !== undefined && (
            <details className="mt-2">
              <summary className="cursor-pointer">Your prediction</summary>
              <p className="mt-2">
                {c.diagnostic.question} ·{" "}
                {c.diagnostic.choices[c.diagnostic.answer]}
                <br />
                {c.diagnostic.explanation}
              </p>
            </details>
          )}
        </div>
      )}
      {(c.jobId || c.completed || c.practice.choice !== undefined) && (
        <div className="my-2">
          <button
            className={link}
            aria-expanded={expanded}
            onClick={() => set(!expanded)}
          >
            {c.practice.choice === undefined
              ? "Try a new example"
              : "Review practice"}
          </button>
          {expanded && (
            <div className={panel}>
              {c.diagnostic.choice === undefined &&
                c.practice.choice === undefined && (
                  <p>Starting practice skips this chapter’s prediction.</p>
                )}
              <Check
                check={c.practice}
                locked={locked}
                submit={(choice) => answer(i, "practice", choice)}
              />
            </div>
          )}
        </div>
      )}
    </>
  );
}
