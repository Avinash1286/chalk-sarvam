import { useEffect, useId, useRef, useState } from "react";
import {
  ArrowRight,
  BookOpenCheck,
  ChevronDown,
  CircleCheck,
  CircleHelp,
  Compass,
  Lightbulb,
} from "lucide-react";
import type { LearningPath } from "./Paths";
import { needsReview } from "./revision";
import "./pathChecks.css";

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

type Shared = {
  path: LearningPath;
  locked: boolean;
  answer: Answer;
  navigate: (index: number) => void;
};

function Check({
  check,
  locked,
  submit,
}: {
  check: KnowledgeCheck;
  locked: boolean;
  submit: (option: number) => void;
}) {
  const title = useId();
  const question = useRef<HTMLHeadingElement>(null);
  const result = useRef<HTMLDivElement>(null);
  const submitted = check.answer !== undefined;
  useEffect(() => {
    // Keep the next keyboard action near the question when a choice disappears.
    const target = submitted ? result.current : question.current;
    target?.focus({ preventScroll: true });
    target?.closest(".path-question")?.scrollIntoView({ block: "nearest" });
  }, [submitted]);
  return (
    <div className="path-question" role="group" aria-labelledby={title}>
      <h3 id={title} tabIndex={-1} ref={question} dir="auto">
        {check.question}
      </h3>
      {check.answer === undefined ? (
        <>
          <small>Chalk saves your first answer.</small>
          {check.choices.map((option, i) => (
            <button
              type="button"
              className="path-choice"
              key={i}
              onClick={() => submit(i)}
              disabled={locked}
            >
              <span aria-hidden="true">{String.fromCharCode(65 + i)}</span>
              <span dir="auto">{option}</span>
            </button>
          ))}
          <button
            type="button"
            className="path-unsure"
            disabled={locked}
            onClick={() => submit(-1)}
          >
            <CircleHelp size={16} aria-hidden="true" /> I’m not sure
          </button>
        </>
      ) : (
        <div
          className="path-feedback"
          data-correct={check.correct}
          tabIndex={-1}
          ref={result}
          role="status"
        >
          <strong>
            {check.correct ? (
              <CircleCheck size={17} />
            ) : (
              <Lightbulb size={17} />
            )}
            {check.correct ? "Correct" : "Review this idea"}
          </strong>
          {check.choice !== undefined &&
            check.choice >= 0 &&
            !check.correct && (
              <p className="path-previous-choice">
                You chose <bdi>{check.choices[check.choice]}</bdi>
              </p>
            )}
          <p dir="auto">
            <b>{check.choices[check.answer]}</b>
          </p>
          {check.explanation && <p dir="auto">{check.explanation}</p>}
        </div>
      )}
    </div>
  );
}

export function Placement({
  path,
  locked,
  answer,
  navigate,
  index,
  show,
}: Shared & {
  index: number | null;
  show: (index: number) => void;
}) {
  const parts = path.chapters;
  const first = parts.findIndex(
    (c) =>
      c.diagnostic &&
      c.diagnostic.choice === undefined &&
      c.practice?.choice === undefined,
  );
  const answered = parts.filter((c) => c.diagnostic?.correct !== undefined);
  const after = parts.filter((c) => c.practice?.correct !== undefined);
  const question = index === null ? undefined : parts[index].diagnostic;
  const weak = parts.findIndex(needsReview);
  if (first < 0 && !answered.length && !after.length) return null;
  return (
    <aside className="path-placement" aria-label="Starting point">
      <div className="path-check-intro">
        <span className="path-compass">
          <Compass size={21} aria-hidden="true" />
        </span>
        <div>
          <h2>
            {first < 0 && !question
              ? "Check results"
              : "Find your starting point"}
          </h2>
          {first >= 0 && !question && (
            <small>Use your answers to guide new videos.</small>
          )}
        </div>
        {!question && first >= 0 && (
          <button
            className="path-check-button"
            type="button"
            disabled={locked}
            onClick={() => show(first)}
          >
            {answered.length ? "Continue check" : "Check what I know"}
            <ArrowRight size={15} aria-hidden="true" />
          </button>
        )}
      </div>
      {(answered.length > 0 || after.length > 0) && (
        <div className="path-check-stats">
          {answered.length > 0 && (
            <p>
              Predictions ·{" "}
              {answered.filter((c) => c.diagnostic?.correct).length} of{" "}
              {answered.length} correct
            </p>
          )}
          {after.length > 0 && (
            <p>
              Practice · {after.filter((c) => c.practice?.correct).length} of{" "}
              {after.length} correct
            </p>
          )}
        </div>
      )}
      {index !== null && question && (
        <div className="path-check-round">
          <small>
            Chapter {index + 1} of {parts.length} ·{" "}
            <bdi>{parts[index].title}</bdi>
          </small>
          <Check
            key={index}
            check={question}
            locked={locked}
            submit={(choice) => answer(index, "diagnostic", choice)}
          />
          <div className="path-check-actions">
            {question.choice !== undefined && first >= 0 && (
              <button
                type="button"
                className="path-check-button"
                disabled={locked}
                onClick={() => show(first)}
              >
                Next question <ArrowRight size={15} aria-hidden="true" />
              </button>
            )}
            <button
              type="button"
              disabled={locked}
              onClick={() => navigate(index)}
            >
              Back to chapters
            </button>
          </div>
        </div>
      )}
      {weak >= 0 && !question && (
        <button
          type="button"
          className="path-check-link"
          disabled={locked}
          onClick={() => navigate(weak)}
        >
          <span>
            Review first · <bdi>{parts[weak].title}</bdi>
          </span>
          <ArrowRight size={15} aria-hidden="true" />
        </button>
      )}
    </aside>
  );
}

export function ChapterChecks({
  path,
  locked,
  answer,
  navigate,
  index: i,
}: Shared & { index: number }) {
  const [expanded, set] = useState(false);
  const { diagnostic, practice, completed, jobId } = path.chapters[i];
  const known = practice?.correct ?? diagnostic?.correct;
  const practiceCheck =
    jobId || completed || practice?.choice !== undefined ? practice : undefined;
  if (known === undefined && !practiceCheck) return null;
  const prereq = path.chapters
    .slice(0, i)
    .findIndex(
      (part) =>
        !part.completed &&
        !(part.practice?.correct ?? part.diagnostic?.correct),
    );
  return (
    <div className="path-practice">
      {known !== undefined && (
        <>
          <p className="path-check-hint">
            {known ? <CircleCheck size={16} /> : <Lightbulb size={16} />}
            {known
              ? completed
                ? "You’ve covered this idea."
                : "You got this right. Mark it complete when you’re ready."
              : jobId
                ? "Revisit this lesson and explain it in your own words."
                : "Start with a concrete example to build up this idea."}
          </p>
          {!known && prereq >= 0 && (
            <button
              type="button"
              className="path-check-link"
              disabled={locked}
              onClick={() => navigate(prereq)}
            >
              <span>
                Prerequisite · <bdi>{path.chapters[prereq].title}</bdi>
              </span>
              <ArrowRight size={15} aria-hidden="true" />
            </button>
          )}
          {diagnostic?.answer !== undefined && (
            <details>
              <summary>Your prediction</summary>
              <p dir="auto">{diagnostic.question}</p>
              {diagnostic.choice !== undefined && (
                <p>
                  You chose{" "}
                  <bdi>
                    {diagnostic.choice === -1
                      ? "I’m not sure"
                      : diagnostic.choices[diagnostic.choice]}
                  </bdi>
                </p>
              )}
              <p>
                Correct answer ·{" "}
                <b>
                  <bdi>{diagnostic.choices[diagnostic.answer]}</bdi>
                </b>
              </p>
              {diagnostic.explanation && (
                <p dir="auto">{diagnostic.explanation}</p>
              )}
            </details>
          )}
        </>
      )}
      {practiceCheck && (
        <>
          <button
            type="button"
            className="path-practice-toggle"
            disabled={locked}
            aria-expanded={expanded}
            onClick={() => set(!expanded)}
          >
            <BookOpenCheck size={17} aria-hidden="true" />
            {practiceCheck.choice === undefined
              ? "Try a new example"
              : "Review practice"}
            <ChevronDown size={16} aria-hidden="true" />
          </button>
          {expanded && (
            <div>
              {diagnostic &&
                diagnostic.choice === undefined &&
                practiceCheck.choice === undefined && (
                  <small>
                    Answering this skips the prediction for this chapter.
                  </small>
                )}
              <Check
                check={practiceCheck}
                locked={locked}
                submit={(choice) => answer(i, "practice", choice)}
              />
            </div>
          )}
        </>
      )}
    </div>
  );
}
