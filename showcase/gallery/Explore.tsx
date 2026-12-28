import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Languages,
  Play,
  RotateCcw,
  Route,
} from "lucide-react";
import { GuidedTutor } from "./Example";
import { NoteChapters } from "./StudyGuide";
import "./explore.css";

const recording = "/lesson/neurons";
export const explorePath = recording + "#explore";
const stops = ["notes", "spot", "tutor", "teach", "progress"] as const;
type Stop = (typeof stops)[number];
const board = "/media/neurons.jpg";

function Notes({ hi, onPlayed }: { hi: boolean; onPlayed: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const player = video.current!;
    return () => player.pause();
  }, []);
  useEffect(() => {
    const tracks = video.current!.textTracks;
    if (!tracks[1]) return;
    tracks[0].mode = hi ? "disabled" : "showing";
    tracks[1].mode = hi ? "showing" : "disabled";
  }, [hi]);
  return (
    <div className="explore-grid">
      <div>
        <div className="film">
          <video
            ref={video}
            aria-label={
              hi ? "तंत्रिका कोशिकाएँ कैसे बात करती हैं" : "How Neurons Communicate"
            }
            src="/media/neurons.mp4"
            controls
            playsInline
            preload="metadata"
            poster={board}
            onPlaying={onPlayed}
            onError={(event) => {
              if (event.target === event.currentTarget) setFailed(true);
            }}
          >
            <track
              kind="captions"
              src="/media/neurons.vtt"
              srcLang="en"
              label="English"
            />
            <track
              kind="subtitles"
              src="/media/neurons.hi.vtt"
              srcLang="hi"
              label="हिन्दी"
            />
          </video>
        </div>
        {failed && (
          <p role="alert">
            {hi
              ? "वीडियो नहीं चल पाया। आप PDF और बाकी अभ्यास देख सकते हैं।"
              : "The recording couldn’t load. The PDF and remaining activities are available."}
          </p>
        )}
      </div>
      <section>
        <h2>{hi ? "नोट्स से चित्र तक" : "From notes to drawings"}</h2>
        <p>
          {hi
            ? "रासायनिक सिनेप्स में दो कोशिकाओं के बीच एक छोटा सा अंतर होता है। नीचे कोई विषय चुनें। आवाज़ और PDF अंग्रेज़ी में हैं।"
            : "At a chemical synapse, a tiny gap separates two neurons. Read the sample PDF or play a topic to see what crosses it."}
        </p>
        <NoteChapters
          hi={hi}
          video={video}
          stop={() => video.current?.pause()}
        />
      </section>
    </div>
  );
}

// Positions in explore.css are tied to poster frame 519 of the reviewed MP4.
// The labels describe the picture even when the learner cannot see the pins.
function parts(hi: boolean) {
  return [
    {
      id: "axon",
      name: hi ? "ऐक्सॉन" : "Axon",
      label: hi ? "लंबा नीला तंतु" : "Long blue fibre",
      prompt: hi
        ? "विद्युत संकेत किससे होकर सिरे तक जाता है?"
        : "What carries the electrical signal to the terminal?",
      explanation: hi
        ? "ऐक्सॉन विद्युत संकेत को तंत्रिका के सिरे तक ले जाता है।"
        : "The axon carries the electrical signal to the sending neuron’s terminal.",
    },
    {
      id: "gap",
      name: hi ? "न्यूरोट्रांसमीटर" : "Neurotransmitters",
      label: hi ? "बीच में छोटे बिंदु" : "Dots between the cells",
      prompt: hi
        ? "दोनों कोशिकाओं के बीच की खाली जगह को पार करके संदेश कौन पहुँचाता है?"
        : "What crosses the gap between these neurons?",
      explanation: hi
        ? "ये बिंदु न्यूरोट्रांसमीटर हैं। ये रासायनिक संदेशवाहक दोनों कोशिकाओं के बीच की खाली जगह पार करते हैं।"
        : "The dots represent neurotransmitters. These chemical messengers cross the gap.",
    },
    {
      id: "receptor",
      name: hi ? "रिसेप्टर" : "Receptors",
      label: hi ? "दाईं ओर हरी आकृतियाँ" : "Green shapes on the right",
      prompt: hi
        ? "संदेशवाहक अगली कोशिका की सतह पर किससे जुड़ते हैं?"
        : "Where do the messengers bind on the next neuron?",
      explanation: hi
        ? "ये हरे रिसेप्टर संदेशवाहकों से जुड़ते हैं। इससे अगली कोशिका के संकेत भेजने की संभावना बदलती है।"
        : "The green receptors bind the messengers. This changes how likely the next neuron is to fire.",
    },
  ];
}

function Spot({
  hi,
  found,
  advance,
}: {
  hi: boolean;
  found: number;
  advance: () => void;
}) {
  const items = parts(hi);
  const [picked, pick] = useState<number | null>(null);
  const done = found === items.length;
  const correct = picked !== null && picked === found - 1;
  function choose(i: number) {
    pick(i);
    if (i === found) advance();
  }
  return (
    <div className="explore-grid">
      <div
        className="explore-diagram"
        role="group"
        aria-labelledby="spot-title"
      >
        <img
          src={board}
          alt={
            hi
              ? "बाईं नीली कोशिका और दाईं नारंगी कोशिका के बीच छोटा सा अंतर है।"
              : "A small gap separates the blue neuron on the left from the orange one on the right."
          }
        />
        {items.map(({ id, name, label }, i) => (
          <button
            key={id}
            data-explore-spot={id}
            disabled={i < found}
            aria-label={i + 1 + " · " + (i < found ? name : label)}
            title={i < found ? name : label}
            onClick={() => choose(i)}
          >
            {i < found ? <Check /> : i + 1}
          </button>
        ))}
      </div>
      <section>
        <p>
          {done
            ? hi
              ? "मिले हुए हिस्से"
              : "Parts found"
            : hi
              ? "चित्र पर अंक चुनें"
              : "Pick a number on the drawing"}{" "}
          · {found}/{items.length}
        </p>
        <div aria-live="polite" aria-atomic="true">
          {picked !== null && (
            <p className="explore-hint" data-correct={correct}>
              <strong>
                {correct
                  ? hi
                    ? "सही। "
                    : "That’s right. "
                  : hi
                    ? "फिर कोशिश करें। "
                    : "Try another number. "}
              </strong>
              {items[picked].explanation}
            </p>
          )}
          <h2 id="spot-title">
            {done
              ? hi
                ? "पूरा रास्ता मिल गया"
                : "You traced the signal"
              : items[found].prompt}
          </h2>
        </div>
        <ol className="explore-key">
          {items.map(({ id, name, label, explanation }, i) => (
            <li key={id} data-found={i < found}>
              <span>{i + 1}</span>
              {done && picked === null ? explanation : i < found ? name : label}
              {i < found && <Check />}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

function TeachBack({
  hi,
  compared,
  compare,
  covered,
  toggle,
}: {
  hi: boolean;
  compared: boolean;
  compare: () => void;
  covered: boolean[];
  toggle: (index: number) => void;
}) {
  const ideas = hi
    ? [
        "विद्युत संकेत ऐक्सॉन के सिरे पर कैल्शियम के लिए रास्ते खोलता है।",
        "कैल्शियम आयन अंदर आते हैं। इससे छोटी थैलियाँ झिल्ली से जुड़कर रासायनिक संदेशवाहक छोड़ती हैं।",
        "संदेशवाहक खाली जगह पार करके रिसेप्टर से जुड़ते हैं। इससे अगली कोशिका के संकेत भेजने की संभावना बदलती है।",
      ]
    : [
        "An electrical signal opens calcium channels at the end of the axon.",
        "Calcium ions enter. This triggers tiny sacs called vesicles to fuse with the membrane and release chemical messengers.",
        "The messengers cross the gap and bind to receptors. This changes how likely the next neuron is to fire.",
      ];
  return (
    <div className="explore-grid">
      <img
        className="explore-picture"
        src={board}
        alt={
          hi
            ? "एक तंत्रिका से दूसरी तक संदेश का रास्ता"
            : "The signal travels from the blue neuron to the orange neuron."
        }
      />
      <section>
        <h2>{hi ? "किसी दोस्त को समझाएँ" : "Explain it to a friend"}</h2>
        <p>
          {hi
            ? "बिना छुए ये कोशिकाएँ कैसे बात करती हैं? अपने शब्दों में बोलें या मन में सोचें। माइक्रोफ़ोन बंद है।"
            : "How do these cells communicate without touching? Try explaining it in your own words, aloud or silently. No microphone is used."}
        </p>
        <button
          className="action"
          data-explore-teach
          aria-expanded={compared}
          aria-controls="teach-checklist"
          onClick={compare}
        >
          {compared
            ? hi
              ? "उदाहरण छिपाएँ"
              : "Hide example"
            : hi
              ? "उदाहरण से मिलाएँ"
              : "Compare with an example"}
        </button>
        <fieldset id="teach-checklist" hidden={!compared}>
          <legend>
            {hi ? "आपने कौन सी बातें बताईं?" : "Which ideas did you cover?"}
          </legend>
          {ideas.map((idea, i) => (
            <label key={i}>
              <input
                type="checkbox"
                checked={covered[i]}
                onChange={() => toggle(i)}
              />
              {idea}
            </label>
          ))}
          <p role="status">
            {covered.every(Boolean)
              ? hi
                ? "तीनों बातें शामिल हैं।"
                : "You marked all three ideas."
              : hi
                ? "छूटी हुई बातों को जोड़कर फिर से समझाएँ।"
                : "Try again with any ideas you missed."}
          </p>
        </fieldset>
      </section>
    </div>
  );
}

export function Explore() {
  const [hi, setHi] = useState(false);
  const [step, setStep] = useState<Stop>("notes");
  const [played, setPlayed] = useState(false);
  const [found, setFound] = useState(0);
  const [drawing, setDrawing] = useState(false);
  const [compared, setCompared] = useState(false);
  const [covered, setCovered] = useState([false, false, false]);
  const sheet = useRef<HTMLDivElement>(null);
  const done = [
    played,
    found === parts(hi).length,
    drawing,
    covered.every(Boolean),
  ];
  const count = done.filter(Boolean).length;
  const labels = hi
    ? ["नोट्स", "चित्र", "शिक्षक", "समझाएँ", "प्रगति"]
    : ["Notes", "Diagram", "Tutor", "Teach back", "Progress"];
  const current = stops.indexOf(step);
  const next = stops[current + 1];
  // Wait for the new region label and content before moving keyboard focus.
  const previousStep = useRef(step);
  useLayoutEffect(() => {
    if (previousStep.current === step) return;
    previousStep.current = step;
    sheet.current?.focus({ preventScroll: true });
    sheet.current?.closest("main")?.scrollTo(0, 0);
  }, [step]);
  function reset() {
    setPlayed(false);
    setFound(0);
    setDrawing(false);
    setCompared(false);
    setCovered([false, false, false]);
    setStep("notes");
  }

  return (
    <article
      className="library explore"
      lang={hi ? "hi" : "en"}
      data-explore={step}
    >
      <div className="lesson-tools">
        <a className="back" href="/">
          <ArrowLeft />
          {hi ? "गैलरी" : "Gallery"}
        </a>
        <button
          className="action"
          data-explore-language
          lang={hi ? "en" : "hi"}
          onClick={() => setHi(!hi)}
        >
          <Languages />
          {hi ? "English" : "हिन्दी"}
        </button>
      </div>
      <div className="explore-intro">
        <span>
          <Route />
          {hi
            ? "Chalk को जानें · निर्देशित उदाहरण"
            : "Explore Chalk · Guided preview"}
        </span>
        <h1>
          {hi
            ? "दो तंत्रिका कोशिकाएँ आपस में कैसे बात करती हैं?"
            : "How do two neurons talk?"}
        </h1>
      </div>
      <nav
        className="explore-map"
        aria-label={hi ? "अभ्यास का नमूना" : "Sample learning roadmap"}
      >
        {stops.map((id, i) => (
          <button
            key={id}
            data-explore-step={id}
            aria-current={id === step ? "step" : undefined}
            aria-label={
              labels[i] + (done[i] ? (hi ? " · पूरा" : " · completed") : "")
            }
            onClick={() => setStep(id)}
          >
            <span>{done[i] ? <Check /> : i + 1}</span>
            {labels[i]}
          </button>
        ))}
      </nav>
      <div
        className="explore-sheet"
        ref={sheet}
        tabIndex={-1}
        role="region"
        aria-label={labels[current]}
      >
        {step === "notes" && <Notes hi={hi} onPlayed={() => setPlayed(true)} />}
        {step === "spot" && (
          <Spot hi={hi} found={found} advance={() => setFound(found + 1)} />
        )}
        {step === "tutor" && (
          <GuidedTutor hi={hi} onFinished={() => setDrawing(true)} />
        )}
        {step === "teach" && (
          <TeachBack
            hi={hi}
            compared={compared}
            compare={() => setCompared(!compared)}
            covered={covered}
            toggle={(index) =>
              setCovered(
                covered.map((value, i) => (i === index ? !value : value)),
              )
            }
          />
        )}
        {step === "progress" && (
          <section className="explore-report">
            <h2>
              {hi ? "आपकी प्रगति" : "Your progress"} · {count}/{done.length}
            </h2>
            <p>
              {hi
                ? "किसी गतिविधि को फिर से खोलें। यह इसी उदाहरण की प्रगति है।"
                : "Pick any activity to revisit. These checks reflect only what you tried here."}
            </p>
            {(hi
              ? [
                  "नोट्स के साथ वीडियो चलाएँ",
                  "चित्र के तीन हिस्से खोजें",
                  "शिक्षक का पूरा चित्र देखें",
                  "तीनों विचार अपने शब्दों में समझाएँ",
                ]
              : [
                  "Play the recording with notes",
                  "Find all three parts of the diagram",
                  "Reach the last drawing in a tutor answer",
                  "Check all three ideas in your explanation",
                ]
            ).map((label, i) => (
              <button
                key={i}
                data-explore-review={stops[i]}
                onClick={() => setStep(stops[i])}
              >
                <span>
                  {done[i] && <Check />}
                  {label}
                </span>
                <strong>
                  {done[i] ? (hi ? "पूरा" : "Done") : hi ? "अभ्यास करें" : "Try it"}{" "}
                  <ArrowRight />
                </strong>
              </button>
            ))}
          </section>
        )}
      </div>
      <div className="explore-controls">
        {step === "progress" ? (
          <>
            <button className="action" data-explore-reset onClick={reset}>
              <RotateCcw />
              {hi ? "फिर से शुरू करें" : "Start over"}
            </button>
            <a className="action primary" href={recording}>
              <Play />
              {hi ? "पूरा पाठ" : "Open full lesson"}
            </a>
          </>
        ) : (
          <>
            <p>
              {hi ? "पूरी गतिविधियाँ" : "Activities complete"} · {count}/
              {done.length}
            </p>
            <button
              className="action primary"
              data-explore-next
              onClick={() => setStep(next)}
            >
              {hi ? "आगे" : "Next"} · {labels[current + 1]} <ArrowRight />
            </button>
          </>
        )}
      </div>
      <p className="footnote">
        {hi
          ? "यह पहले से तैयार उदाहरण है। पेज बंद करने या रिफ़्रेश करने पर प्रगति मिट जाती है।"
          : "This guided preview uses prepared examples. Progress clears when you leave or reload it."}
      </p>
    </article>
  );
}
