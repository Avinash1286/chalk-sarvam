import { lengthLabel } from "./player";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  CircleCheck,
  RotateCcw,
  Trophy,
  X,
} from "lucide-react";

export type QuestionText = {
  question: string;
  choices: string[];
  explanation: string;
};

export type Question = QuestionText & {
  answer: number;
  startMs: number;
  endMs: number;
};

export const copy = {
  en: {
    practice: "Practice",
    right: "Correct",
    wrong: "Not quite",
    next: "Next",
    result: "Results",
    replay: "Replay",
    retry: "Retry missed questions",
    restart: "Start over",
    done: "Practice complete",
  },
  hi: {
    practice: "अभ्यास",
    right: "सही जवाब",
    wrong: "यह जवाब सही नहीं है",
    next: "अगला सवाल",
    result: "नतीजा",
    replay: "फिर देखें",
    retry: "छूटे हुए सवाल फिर हल करें",
    restart: "फिर से शुरू करें",
    done: "अभ्यास पूरा हुआ",
  },
  bn: {
    practice: "অনুশীলন",
    right: "সঠিক উত্তর",
    wrong: "এই উত্তরটি ঠিক নয়",
    next: "পরের প্রশ্ন",
    result: "ফলাফল",
    replay: "আবার দেখুন",
    retry: "ভুল হওয়া প্রশ্নগুলো আবার করুন",
    restart: "আবার শুরু করুন",
    done: "অনুশীলন শেষ",
  },
  mr: {
    practice: "सराव",
    right: "बरोबर",
    wrong: "हे उत्तर बरोबर नाही",
    next: "पुढचा प्रश्न",
    result: "निकाल",
    replay: "पुन्हा पाहा",
    retry: "चुकलेले प्रश्न पुन्हा सोडवा",
    restart: "पुन्हा सुरू करा",
    done: "सराव पूर्ण झाला",
  },
  ta: {
    practice: "பயிற்சி",
    right: "சரியான பதில்",
    wrong: "இந்தப் பதில் சரியில்லை",
    next: "அடுத்த கேள்வி",
    result: "முடிவு",
    replay: "மீண்டும் பார்க்க",
    retry: "தவறான பதில்களைத் திருத்துங்கள்",
    restart: "மீண்டும் தொடங்குங்கள்",
    done: "பயிற்சி முடிந்தது",
  },
  te: {
    practice: "సాధన",
    right: "సరైన సమాధానం",
    wrong: "ఈ సమాధానం సరైనది కాదు",
    next: "తర్వాతి ప్రశ్న",
    result: "ఫలితం",
    replay: "మళ్లీ చూడండి",
    retry: "తప్పిన ప్రశ్నలను మళ్లీ ప్రయత్నించండి",
    restart: "మళ్లీ మొదలుపెట్టండి",
    done: "సాధన పూర్తయింది",
  },
};

export type Language = keyof typeof copy;

export function Practice({
  questions,
  translations,
  language,
  open,
  stop,
  replay,
  onComplete,
}: {
  questions: Question[];
  translations?: QuestionText[];
  language: Language;
  open: boolean;
  stop: () => void;
  replay: (question: Question) => void;
  onComplete: () => void;
}) {
  const labels = copy[language];
  const heading = useRef<HTMLHeadingElement>(null);
  const actions = useRef<HTMLDivElement>(null);
  const [round, setRound] = useState(questions);
  const [position, setPosition] = useState(0);
  const [missed, setMissed] = useState<Question[]>([]);
  const [choice, setChoice] = useState<number | null>(null);
  // Rounds and retries retain the same original objects and grading keys.
  // A language switch replaces only the words the learner sees.
  const current = round[position];
  const display = translations?.[questions.indexOf(current)] ?? current;
  const answered = choice !== null;
  const score = questions.length - missed.length;
  useEffect(() => {
    if (open) heading.current?.focus();
  }, [open, position, round]);
  useEffect(() => {
    if (answered) actions.current?.scrollIntoView({ block: "nearest" });
  }, [answered]);

  function choose(index: number) {
    if (answered) return;
    stop();
    setChoice(index);
    if (index !== current.answer) setMissed([...missed, current]);
  }
  function advance() {
    stop();
    setChoice(null);
    setPosition(position + 1);
    if (position + 1 === round.length && !missed.length) onComplete();
  }
  function start(items: Question[]) {
    stop();
    setRound(items);
    setMissed([]);
    setPosition(0);
  }

  return (
    <section
      className="practice"
      lang={language}
      hidden={!open}
      id="practice"
      aria-label={labels.practice}
    >
      {current ? (
        <>
          <header>
            <strong>{labels.practice}</strong>
            <span>
              {position + 1} / {round.length}
            </span>
          </header>
          <div className="practice-progress" aria-hidden="true">
            {round.map((q, i) => (
              <span key={q.question} data-active={i <= position} />
            ))}
          </div>
          <h2 className="practice-question" tabIndex={-1} ref={heading}>
            {display.question}
          </h2>
          <div className="practice-choices">
            {display.choices.map((text, i) => {
              const correct = answered && i === current.answer;
              const wrong = choice === i && !correct;
              return (
                <button
                  className="practice-choice"
                  key={i}
                  aria-disabled={answered}
                  aria-pressed={choice === i}
                  tabIndex={answered ? -1 : 0}
                  data-mark={correct ? "right" : wrong ? "wrong" : undefined}
                  onClick={() => choose(i)}
                >
                  <span aria-hidden="true">
                    {correct ? (
                      <Check />
                    ) : wrong ? (
                      <X />
                    ) : (
                      String.fromCharCode(65 + i)
                    )}
                  </span>
                  {text}
                </button>
              );
            })}
          </div>
          <div role="status" aria-live="polite" aria-atomic="true">
            {answered && (
              <div
                className="practice-feedback"
                data-correct={choice === current.answer}
              >
                <strong>
                  {choice === current.answer ? labels.right : labels.wrong}
                </strong>
                {choice !== current.answer && (
                  <b>{display.choices[current.answer]}</b>
                )}
                <p>{display.explanation}</p>
              </div>
            )}
          </div>
          {answered && (
            <div ref={actions} className="actions">
              <button
                data-replay
                className="action"
                onClick={() => replay(current)}
              >
                <RotateCcw />
                {labels.replay}{" "}
                <time>{lengthLabel(current.startMs / 1000)}</time>
              </button>
              <button data-advance className="action primary" onClick={advance}>
                {position + 1 < round.length ? labels.next : labels.result}{" "}
                <ArrowRight />
              </button>
            </div>
          )}
        </>
      ) : (
        <div className="practice-result" data-score={score}>
          {missed.length ? <CircleCheck /> : <Trophy />}
          <h2 ref={heading} tabIndex={-1}>
            {missed.length ? labels.result : labels.done}
          </h2>
          <strong>
            {score} / {questions.length}
          </strong>
          {missed.length > 0 && (
            <button
              data-retry
              className="action primary"
              onClick={() => start(missed)}
            >
              {labels.retry} <ArrowRight />
            </button>
          )}
          <button
            data-restart
            className="action"
            onClick={() => start(questions)}
          >
            <RotateCcw /> {labels.restart}
          </button>
        </div>
      )}
    </section>
  );
}
