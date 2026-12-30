import { useId, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Clock3,
  Flag,
  ListOrdered,
  Loader2,
  Play,
  Video,
} from "lucide-react";
import type { Config } from "./api";
import type { LearningPath } from "./Paths";
import { languageName } from "./PathLibrary";
import { Placement, ChapterChecks, type Answer } from "./PathChecks";
import { SelectMenu } from "./SelectMenu";
import { lengthLabel } from "./SettingsPage";
import { suggestedChapter, needsReview } from "./revision";

function ChapterFailure({
  chapter,
  disabled,
  error,
  retry,
  refresh,
}: {
  chapter: LearningPath["chapters"][number];
  disabled: boolean;
  error?: string;
  retry: (jobId: string) => void;
  refresh: () => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const { jobId, jobStatus, jobError, canRetry } = chapter;
  if (!jobId || jobStatus !== "failed") return null;
  return (
    <div className="path-failure">
      <p role="alert" className="font-medium text-destructive">
        {jobError === "plan_invalid"
          ? "The chapter plan failed validation before any scenes were created."
          : canRetry
            ? "Generation stopped before any scenes were created."
            : "Generation stopped. Open the lesson for details."}
      </p>
      {canRetry &&
        (error ? (
          <>
            <p role="alert">{error}</p>
            <button className="learn-more" onClick={refresh}>
              Check chapter status
            </button>
          </>
        ) : confirm ? (
          <>
            <p>
              Retrying uses the original model and settings. This is a new paid
              request and may incur additional charges.
            </p>
            <div className="flex flex-wrap gap-2">
              <button
                className="learn-more"
                disabled={disabled}
                onClick={() => setConfirm(false)}
              >
                Cancel
              </button>
              <button
                className="learn-primary"
                disabled={disabled}
                onClick={() => retry(jobId)}
              >
                Confirm paid retry
              </button>
            </div>
          </>
        ) : (
          <button
            className="learn-more"
            disabled={disabled}
            onClick={() => setConfirm(true)}
          >
            Retry chapter
          </button>
        ))}
    </div>
  );
}

type Props = {
  path: LearningPath;
  initialChapter?: number;
  config: Config;
  busy: boolean;
  canGenerate: boolean;
  seconds: number;
  setSeconds: (seconds: number) => void;
  unavailable: string;
  toggle: (i: number) => void;
  answer: Answer;
  lesson: (i: number) => void;
  retry: (i: number, id: string, onError: (s: string) => void) => void;
  refresh: (i: number) => void;
};

export function PathStudy({
  path,
  initialChapter,
  config,
  busy,
  canGenerate,
  seconds,
  setSeconds,
  unavailable,
  answer,
  toggle,
  lesson,
  retry,
  refresh,
}: Props) {
  const { chapters } = path;
  const total = chapters.length;
  const done = chapters.filter((c) => c.completed).length;
  const next = suggestedChapter(chapters);
  const [index, choose] = useState(() =>
    initialChapter !== undefined && chapters[initialChapter]
      ? initialChapter
      : Math.max(0, next),
  );
  const [expanded, show] = useState(false);
  const [checking, check] = useState(false);
  // Navigating or taking a quiz must not clear an unconfirmed paid retry.
  // Reloading the path reads the current job link before offering a retry.
  const [retryErrors, setRetryErrors] = useState<Record<string, string>>({});
  const heading = useRef<HTMLHeadingElement>(null);
  const outline = useId();
  const c = chapters[index];
  const inCheck =
    checking &&
    !!c.diagnostic &&
    (c.diagnostic.choice !== undefined || c.practice?.choice === undefined);
  const working = c.jobStatus === "running" || c.jobStatus === "queued";
  const navigate = (i: number) => {
    choose(i);
    check(false);
    show(false);
    requestAnimationFrame(() => {
      const el = heading.current;
      el?.focus({ preventScroll: true });
      if (
        el &&
        (el.getBoundingClientRect().top < 0 ||
          el.getBoundingClientRect().bottom > window.innerHeight - 135)
      )
        el.closest("article")?.scrollIntoView({ block: "start" });
    });
  };
  const shared = { path, locked: busy, answer, navigate };
  return (
    <>
      <header className="path-overview">
        <div>
          <span className="path-meta">
            <span>{path.level}</span>
            <span>{languageName(config, path.language)}</span>
          </span>
          <h1 dir="auto">{path.title || path.goal}</h1>
          {path.title && path.title !== path.goal && (
            <p dir="auto">{path.goal}</p>
          )}
        </div>
        <div className="path-progress" data-done={done === total}>
          <div role="status">
            <span>
              {done} of {total} complete
            </span>
            {done === total ? (
              <strong>
                <Flag size={14} /> Path complete
              </strong>
            ) : (
              <strong>{Math.round((100 * done) / total)}%</strong>
            )}
          </div>
          <progress aria-label="Chapters completed" value={done} max={total} />
        </div>
      </header>
      <div className="path-layout">
        <nav className="path-map" aria-label="Chapter map">
          <h2>
            Chapters <span>{total}</span>
          </h2>
          <button
            className="path-expand"
            aria-expanded={expanded}
            aria-controls={outline}
            aria-label={expanded ? "Hide chapters" : "Show chapters"}
            onClick={() => show(!expanded)}
          >
            <ListOrdered size={18} />{" "}
            {expanded ? "Hide chapters" : "All chapters"}
            <ChevronDown size={17} />
          </button>
          <ol id={outline} data-open={expanded}>
            {chapters.map((step, i) => (
              <li key={i}>
                <button
                  aria-label={
                    "Chapter " +
                    (i + 1) +
                    " · " +
                    step.title +
                    (step.completed ? " · Complete" : "")
                  }
                  disabled={busy}
                  aria-current={i === index ? "step" : undefined}
                  onClick={() => navigate(i)}
                >
                  <span className="path-step" data-done={step.completed}>
                    {step.completed ? (
                      <Check strokeWidth={2.8} size={15} />
                    ) : (
                      i + 1
                    )}
                  </span>
                  <span className="path-node">
                    <bdi>{step.title}</bdi>
                    {step.jobStatus === "failed" ? (
                      <small className="is-error">Video stopped</small>
                    ) : step.jobStatus === "running" ||
                      step.jobStatus === "queued" ? (
                      <small>Generating video</small>
                    ) : step.completed ? (
                      <small className="is-done">Complete</small>
                    ) : needsReview(step) ? (
                      <small className="is-review">Review</small>
                    ) : i === next ? (
                      <small>Up next</small>
                    ) : step.jobId ? (
                      <small>Lesson saved</small>
                    ) : null}
                  </span>
                  {i === index && <ChevronRight size={17} />}
                </button>
              </li>
            ))}
          </ol>
        </nav>
        <div className="path-study">
          {!inCheck && (
            <article
              className="path-current"
              key={index}
              aria-labelledby="path-active"
            >
              <div className="path-focus">
                <div className="path-context">
                  <span className="path-tag">
                    Chapter {index + 1} of {total}
                  </span>
                  {c.completed ? (
                    <span className="is-done">
                      <CheckCircle2 size={15} />
                      Complete
                    </span>
                  ) : working ? (
                    <span>
                      <Loader2 size={15} className="animate-spin" />
                      Generating
                    </span>
                  ) : c.jobStatus === "complete" ? (
                    <span>
                      <Video size={16} />
                      Video ready
                    </span>
                  ) : null}
                </div>
                <h2 id="path-active" ref={heading} tabIndex={-1} dir="auto">
                  {c.title}
                </h2>
                <p dir="auto">{c.objective}</p>
                <ChapterFailure
                  key={c.jobId}
                  chapter={c}
                  disabled={!canGenerate || busy}
                  error={c.jobId ? retryErrors[c.jobId] : undefined}
                  retry={(id) =>
                    retry(index, id, (message) =>
                      setRetryErrors((old) => ({ ...old, [id]: message })),
                    )
                  }
                  refresh={() => refresh(index)}
                />
                {!c.jobId && unavailable && <p role="alert">{unavailable}</p>}
                <div className="path-actions">
                  <div>
                    <button
                      className={
                        c.jobStatus === "failed"
                          ? "learn-more"
                          : "learn-primary"
                      }
                      disabled={
                        busy || (!c.jobId && (!canGenerate || !!unavailable))
                      }
                      onClick={() => lesson(index)}
                    >
                      {c.jobId ? (
                        <>
                          <Play size={15} fill="currentColor" />
                          Open lesson
                        </>
                      ) : (
                        <>
                          <Video size={17} />
                          Generate video
                        </>
                      )}
                    </button>
                    {!c.jobId && (
                      <SelectMenu
                        label="Video length"
                        value={String(seconds)}
                        disabled={busy}
                        options={config.durations.map((n) => ({
                          value: String(n),
                          label: lengthLabel(n),
                        }))}
                        onChange={(value) => setSeconds(Number(value))}
                        pill={{
                          icon: Clock3,
                          width: 168,
                          title: "Video length",
                        }}
                      />
                    )}
                  </div>
                  <button
                    className="path-mark"
                    disabled={busy}
                    onClick={() => toggle(index)}
                  >
                    {c.completed ? (
                      <CheckCircle2 size={17} />
                    ) : (
                      <Circle size={17} />
                    )}
                    {c.completed ? "Mark incomplete" : "Mark complete"}
                  </button>
                </div>
              </div>
              <ChapterChecks {...shared} index={index} />
              <div className="path-pager">
                <button
                  aria-label="Previous chapter"
                  disabled={busy || index === 0}
                  onClick={() => navigate(index - 1)}
                >
                  <ArrowLeft size={15} />
                  Previous
                </button>
                {index + 1 < total ? (
                  <button
                    aria-label="Next chapter"
                    disabled={busy}
                    onClick={() => navigate(index + 1)}
                  >
                    Next chapter
                    <ArrowRight size={15} />
                  </button>
                ) : next >= 0 && next !== index ? (
                  <button disabled={busy} onClick={() => navigate(next)}>
                    Next unfinished
                    <ArrowRight size={15} />
                  </button>
                ) : null}
              </div>
            </article>
          )}
          <Placement
            {...shared}
            index={inCheck ? index : null}
            show={(i) => {
              choose(i);
              show(false);
              check(true);
            }}
          />
        </div>
      </div>
    </>
  );
}
