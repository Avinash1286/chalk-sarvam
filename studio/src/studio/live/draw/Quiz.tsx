import {
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type Ref,
} from "react";
import { ArrowRight, Check, PenLine, RotateCcw, X } from "lucide-react";
import "./quiz.css";

type Item = {
  question: string;
  choices: string[];
  answer: string;
  reason: string;
};
type Questions = { title: string; questions: Item[] };
export type QuizHandle = { respond: (text: string) => boolean };
type Props = {
  jobId: string;
  atMs: number;
  language: string;
  onExplain: (prompt: string) => void;
  onClose: () => void;
  quizRef: Ref<QuizHandle>;
};

const letters = "ABCD";
const normalize = (value: string) =>
  value
    .normalize("NFKC")
    .trim()
    .toLowerCase()
    .replace(/[.!?।,]+$/u, "")
    .replace(/\s+/gu, " ");

function spokenChoice(words: string, choices: string[]) {
  const letter =
    /^(?:(?:i choose|my answer is|i think it is) )?(?:(?:option|answer|choice|विकल्प|ऑप्शन) )?([a-d]|ए|बी|सी|डी)$/.exec(
      words,
    );
  if (letter) {
    const index = letters.indexOf(letter[1].toUpperCase());
    return index >= 0 ? index : ["ए", "बी", "सी", "डी"].indexOf(letter[1]);
  }
  const matches = choices.filter((choice) => normalize(choice) === words);
  return matches.length === 1 ? choices.indexOf(matches[0]) : -1;
}

function explain(item: Item, choice: string, language: string) {
  // The board already knows the language, topic and timestamp. Include the
  // exact misconception and answer, leaving the rationale on the quiz.
  return `Draw and explain in ${language}. ${item.question}\nI chose “${choice}”. Why is “${item.answer}” correct?`;
}

export function Quiz(props: Props) {
  return <QuizRound key={props.jobId + ":" + props.atMs} {...props} />;
}

function QuizRound({
  jobId,
  atMs,
  language,
  quizRef,
  onExplain,
  onClose,
}: Props) {
  const [round, setRound] = useState<Questions | "loading" | "error">(
    "loading",
  );
  const [attempt, setAttempt] = useState(0);
  const [index, setIndex] = useState(0);
  const [choice, setChoice] = useState(-1);
  const pane = useRef<HTMLElement>(null);
  const actions = useRef<HTMLDivElement>(null);
  const questions = typeof round === "object" ? round.questions : [];
  const item = questions[index];
  const checked = choice >= 0;
  const last = index === questions.length - 1;

  useEffect(() => {
    const controller = new AbortController();
    // Strict Mode mounts twice in development. Defer the paid POST until
    // after effect cleanup, and never retry automatically on a lost reply.
    async function load() {
      if (controller.signal.aborted) return;
      try {
        const response = await fetch(
          "/v1/jobs/" + encodeURIComponent(jobId) + "/tutor/quiz",
          {
            method: "POST",
            cache: "no-store",
            credentials: "same-origin",
            redirect: "error",
            headers: {
              "Content-Type": "application/json",
              "X-Chalk-Request": "studio-v1",
              "Idempotency-Key": crypto.randomUUID(),
            },
            body: JSON.stringify({ atMs }),
            signal: AbortSignal.any([
              controller.signal,
              AbortSignal.timeout(60000),
            ]),
          },
        );
        if (!response.ok) throw Error();
        const quiz: Questions = await response.json();
        if (!controller.signal.aborted) setRound(quiz);
      } catch {
        if (!controller.signal.aborted) setRound("error");
      }
    }
    queueMicrotask(load);
    return () => controller.abort();
  }, [jobId, atMs, attempt]);

  useLayoutEffect(() => {
    if (checked) actions.current?.scrollIntoView({ block: "nearest" });
    else if (pane.current) pane.current.scrollTop = 0;
  }, [checked, index]);

  function check(i: number) {
    // A tap and a voice final may arrive together. Only the first one wins.
    setChoice((previous) => (previous === -1 ? i : previous));
  }

  function next() {
    if (last) return onClose();
    setIndex(index + 1);
    setChoice(-1);
  }

  function clarify() {
    if (!item || !checked) return;
    onExplain(explain(item, item.choices[choice], language));
  }

  useImperativeHandle(quizRef, () => ({
    respond(text) {
      const words = normalize(text);
      if (
        /^(?:close quiz|stop quiz|end quiz|exit quiz|back to (?:the )?board|done|क्विज़ बंद करो)$/.test(
          words,
        )
      ) {
        onClose();
        return true;
      }
      if (/^(?:(?:next|skip)(?: question)?|अगला सवाल|छोड़ो)$/.test(words)) {
        if (item) next();
        else onClose();
        return true;
      }
      if (item) {
        if (
          checked &&
          /^(?:why|why is that|explain(?: that| this| it| the answer)?|क्यों|समझाओ)$/.test(
            words,
          )
        ) {
          clarify();
          return true;
        }
      }
      const selected = spokenChoice(words, item?.choices ?? []);
      if (selected >= 0) {
        if (item && !checked) check(selected);
        return true;
      }
      // Let an unrelated question continue on the existing board.
      onClose();
      return false;
    },
  }));

  return (
    <section ref={pane} className="dl-quiz" aria-label="Lesson quiz">
      <button
        type="button"
        className="pq-close"
        aria-label="Close quiz"
        onClick={onClose}
      >
        <X size={19} />
      </button>
      <div className="pq-content">
        {round === "loading" && <p role="status">Preparing your quiz…</p>}
        {round === "error" && (
          <>
            <p role="alert">
              Couldn’t load the quiz. Your drawing is still here.
            </p>
            <div className="pq-actions">
              <button type="button" onClick={onClose}>
                Back to board
              </button>
              <button
                type="button"
                className="pq-next"
                onClick={() => {
                  setRound("loading");
                  setAttempt(attempt + 1);
                }}
              >
                Try again <RotateCcw size={16} />
              </button>
            </div>
          </>
        )}
        {item && (
          <>
            <div aria-live="polite" aria-atomic="true">
              <span className="pq-count">
                Question {index + 1} of {questions.length}
              </span>
              {last && <span className="pq-predict">Make a prediction</span>}
              <h2 lang={language} dir="auto">
                {item.question}
              </h2>
            </div>
            <div className="pq-answers">
              {item.choices.map((answer, i) => {
                const right = answer === item.answer;
                const selected = i === choice;
                return (
                  <button
                    type="button"
                    key={i}
                    className="pq-choice"
                    aria-pressed={selected}
                    data-result={
                      checked
                        ? right
                          ? "right"
                          : selected
                            ? "wrong"
                            : undefined
                        : undefined
                    }
                    disabled={checked}
                    onClick={() => check(i)}
                  >
                    <b>{letters[i]}</b>
                    <span lang={language} dir="auto">
                      {answer}
                    </span>
                    {checked &&
                      (right ? (
                        <Check size={19} />
                      ) : (
                        selected && <X size={19} />
                      ))}
                  </button>
                );
              })}
            </div>
            {checked && (
              <p role="status" className="pq-feedback">
                <strong>
                  {item.choices[choice] === item.answer
                    ? "Correct! "
                    : "The answer is " +
                      letters[item.choices.indexOf(item.answer)] +
                      ". "}
                </strong>
                <span lang={language} dir="auto">
                  {item.reason}
                </span>
              </p>
            )}
            <div ref={actions} className="pq-actions">
              {checked ? (
                <>
                  <button type="button" onClick={clarify}>
                    <PenLine size={16} /> Explain
                  </button>
                  <button type="button" className="pq-next" onClick={next}>
                    {last ? "Done" : "Next question"} <ArrowRight size={16} />
                  </button>
                </>
              ) : (
                <button type="button" onClick={next}>
                  Skip
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}
