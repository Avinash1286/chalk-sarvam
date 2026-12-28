import {
  useState,
  useEffect,
  useLayoutEffect,
  useRef,
  type RefObject,
  type ReactNode,
} from "react";
import {
  PenLine,
  Play,
  X,
  ArrowRight,
  Languages,
  CornerUpLeft,
} from "lucide-react";
import { Board } from "../../studio/src/studio/live/Board";
import type { Ink, LiveStep } from "../../studio/src/studio/live/types";
import { clock } from "../../studio/src/studio/live/moment";
import "./example.css";

const ink = (
  kind: Ink["kind"],
  color: Ink["color"],
  points: number[],
  text = "",
): Ink => ({ kind, color, points, text });
const dot = (x: number, y: number, r = 9) =>
  ink("oval", "green", [x - r, y - r, x + r, y + r]);
function illustration(hi: boolean): LiveStep[] {
  return [
    {
      heading: hi ? "कैल्शियम" : "Calcium",
      say: hi
        ? "विद्युत संकेत तंत्रिका के सिरे तक पहुँचता है। आम तौर पर इससे रास्ते खुलते हैं और कैल्शियम अंदर आता है।"
        : "An electrical signal reaches the end of the sending neuron. Normally, it opens channels that let calcium in.",
      draw: [
        ink(
          "curve",
          "ink",
          [390, 35, 385, 95, 218, 158, 146, 256, 197, 327, 270, 335],
        ),
        ink(
          "curve",
          "ink",
          [
            605, 35, 611, 95, 774, 158, 854, 253, 786, 328, 687, 353, 455, 350,
            368, 335,
          ],
        ),
        ink("box", "blue", [270, 302, 302, 364]),
        ink("box", "blue", [338, 302, 370, 364]),
        ink("oval", "purple", [265, 402, 287, 424]),
        ink("oval", "purple", [350, 405, 372, 427]),
        ink("arrow", "purple", [320, 425, 320, 246]),
        ink("text", "purple", [142, 404], hi ? "कैल्शियम" : "Calcium"),
        ink(
          "text",
          "ink",
          [501, 135],
          hi ? "तंत्रिका का सिरा" : "Sending terminal",
        ),
      ],
    },
    {
      heading: hi ? "रुकावट" : "Block entry",
      say: hi
        ? "मान लीजिए कैल्शियम अंदर नहीं आ पाता। तब रासायनिक संदेशों से भरी छोटी थैलियों को झिल्ली से जुड़ने का संकेत नहीं मिलता।"
        : "Now block calcium entry. The little sacs holding chemical messengers lose the usual trigger to fuse with the membrane.",
      draw: [
        ink("line", "red", [278, 291, 362, 375]),
        ink("line", "red", [278, 375, 362, 291]),
        ink("oval", "blue", [542, 192, 676, 326]),
        dot(580, 241),
        dot(632, 231),
        dot(620, 277),
        dot(574, 278),
        dot(602, 303),
        ink("text", "blue", [458, 253], hi ? "थैली" : "Vesicle"),
        ink("text", "red", [170, 242], hi ? "बंद" : "Blocked"),
      ],
    },
    {
      heading: hi ? "असर" : "Result",
      say: hi
        ? "इस संकेत पर बहुत कम रासायनिक संदेश बाहर निकलते हैं। इसलिए अगली तंत्रिका पर इसका असर कम होता है।"
        : "Far fewer messengers cross the gap in response to that signal. The receiving neuron gets a much weaker message.",
      draw: [
        ink("curve", "ink", [100, 522, 270, 490, 472, 478, 680, 478, 900, 514]),
        ...[480, 600, 720].map((x) =>
          ink("line", "green", [
            x - 22,
            453,
            x - 22,
            482,
            x + 22,
            482,
            x + 22,
            453,
          ]),
        ),
        ink("text", "green", [630, 416], hi ? "कम संदेश" : "Fewer messengers"),
        ink("text", "ink", [500, 552], hi ? "अगली तंत्रिका" : "Receiving neuron"),
      ],
    },
  ];
}

// These two branches use the same progressive canvas as Studio. Their drawings
// and explanations are authored here and can be explored without a worker.
function release(hi: boolean): LiveStep[] {
  return [
    {
      heading: hi ? "प्रवेश" : "Entry",
      say: hi
        ? "नीला रास्ता खुलने पर कैल्शियम के आयन अंदर आते हैं। ये बैंगनी बिंदु कैल्शियम हैं। हरे बिंदु रासायनिक संदेशवाहक हैं।"
        : "With the blue channel open, calcium ions can enter. Follow the purple dots. The green dots are a different substance, the chemical messenger.",
      draw: [
        ink(
          "curve",
          "ink",
          [380, 35, 370, 102, 169, 215, 145, 281, 206, 338, 270, 350],
        ),
        ink("box", "blue", [270, 319, 302, 381]),
        ink("box", "blue", [338, 319, 370, 381]),
        ink("curve", "ink", [370, 350, 526, 350, 550, 350]),
        ink("curve", "ink", [656, 350, 798, 340, 854, 245, 632, 103, 615, 35]),
        ink("text", "purple", [150, 411], hi ? "कैल्शियम" : "Calcium"),
        ...[
          [295, 418],
          [320, 375],
          [320, 310],
          [368, 261],
          [414, 243],
        ].map(([x, y]) =>
          ink("oval", "purple", [x - 10, y - 10, x + 10, y + 10]),
        ),
        ink("arrow", "purple", [329, 297, 460, 211]),
        ink(
          "curve",
          "blue",
          [
            550, 350, 550, 300, 531, 258, 550, 213, 604, 190, 653, 215, 670,
            258, 656, 302, 656, 350,
          ],
        ),
        dot(572, 252),
        dot(620, 236),
        dot(637, 268),
        dot(604, 291),
      ],
    },
    {
      heading: hi ? "स्राव" : "Release",
      say: hi
        ? "कैल्शियम के आते ही थैली झिल्ली से जुड़ती है। उसके अंदर के संदेशवाहक दोनों तंत्रिका कोशिकाओं के बीच की जगह में निकलते हैं।"
        : "Calcium triggers the vesicle to fuse with the membrane. Its opening lets the chemical messengers escape into the gap between neurons.",
      draw: [
        ink("text", "blue", [483, 144], hi ? "जुड़ी हुई थैली" : "Fused vesicle"),
        ink("arrow", "green", [604, 314, 604, 407]),
        dot(574, 349),
        dot(639, 368),
        dot(530, 409),
        dot(679, 415),
        ink("text", "green", [814, 400], hi ? "संदेशवाहक" : "Messengers"),
      ],
    },
    {
      heading: hi ? "जुड़ना" : "Binding",
      say: hi
        ? "संदेशवाहक अगली तंत्रिका कोशिका के रिसेप्टर से जुड़ते हैं। इससे उस कोशिका में बिजली का नया संकेत पैदा होने की संभावना बदल जाती है।"
        : "Messengers bind to matching receptors on the next neuron. That changes how likely this neuron is to fire its own electrical signal.",
      draw: [
        ink("curve", "ink", [100, 522, 270, 490, 472, 478, 680, 478, 900, 514]),
        ...[480, 600, 720].flatMap((x) => [
          ink("line", "green", [
            x - 22,
            443,
            x - 22,
            482,
            x + 22,
            482,
            x + 22,
            443,
          ]),
          dot(x, 461, 12),
        ]),
        ink("text", "green", [341, 443], hi ? "रिसेप्टर" : "Receptors"),
        ink("text", "ink", [500, 552], hi ? "अगली तंत्रिका" : "Receiving neuron"),
      ],
    },
  ];
}

function firing(hi: boolean): LiveStep[] {
  return [
    {
      heading: hi ? "एक संकेत" : "One input",
      say: hi
        ? "ज़रूरी नहीं। इस उदाहरण में एक संकेत से कोशिका का वोल्टेज थोड़ा बढ़ता है, लेकिन लाल रेखा तक नहीं पहुँचता।"
        : "Not necessarily. Watch the voltage of the receiving neuron. In this example, one input nudges it upward, but it stays below the red threshold.",
      draw: [
        ink("arrow", "ink", [108, 509, 108, 62]),
        ink("text", "ink", [212, 49], hi ? "वोल्टेज" : "Voltage"),
        ink("arrow", "ink", [108, 509, 941, 509]),
        ink("text", "ink", [847, 548], hi ? "समय" : "Time"),
        ink("line", "red", [108, 271, 939, 271]),
        ink("text", "red", [249, 216], hi ? "ज़रूरी स्तर" : "Threshold"),
        ink(
          "curve",
          "blue",
          [108, 425, 205, 425, 242, 365, 278, 349, 369, 383],
        ),
        ink("text", "blue", [262, 309], hi ? "पहला संकेत" : "First input"),
      ],
    },
    {
      heading: hi ? "जोड़" : "Add inputs",
      say: hi
        ? "पहले संकेत का असर रहते ही दो और उत्तेजक संकेत पहुँचते हैं। उनके असर जुड़ने से वोल्टेज लाल रेखा तक पहुँच जाता है।"
        : "Two more excitatory inputs arrive before the first one fades. Their effects add up and the voltage reaches the threshold.",
      draw: [
        ink("curve", "purple", [369, 383, 408, 321, 464, 335, 520, 271]),
        ink("arrow", "purple", [412, 400, 412, 346]),
        ink("arrow", "purple", [512, 399, 512, 308]),
        ink("text", "purple", [473, 443], hi ? "दो और संकेत" : "Two more inputs"),
      ],
    },
    {
      heading: hi ? "नया संकेत" : "Spike",
      say: hi
        ? "स्तर पार होते ही कोशिका अपना विद्युत संकेत भेजती है। अगर संकेतों के बीच लंबा अंतर होता, तो पहले का असर कम हो जाता और शायद ऐसा न होता।"
        : "Now the neuron fires a brief electrical spike. If those inputs arrived farther apart, the earlier effects might fade before they could add up.",
      draw: [
        ink(
          "curve",
          "green",
          [
            520, 271, 552, 124, 582, 79, 614, 189, 643, 379, 692, 462, 795, 426,
            939, 425,
          ],
        ),
        ink("text", "green", [754, 123], hi ? "विद्युत संकेत" : "Spike"),
      ],
    },
  ];
}

const branches = ["blocked", "release", "firing"] as const;
type Branch = (typeof branches)[number];
function questions(hi: boolean) {
  return {
    blocked: {
      title: hi
        ? "अगर कैल्शियम अंदर न आ पाए तो क्या होगा?"
        : "What if calcium can’t get in?",
      steps: illustration(hi),
    },
    release: {
      title: hi
        ? "अगर रास्ता खुल जाए तो क्या होगा?"
        : "What if the channel opens?",
      steps: release(hi),
    },
    firing: {
      title: hi ? "क्या अगली कोशिका भी संकेत भेजेगी?" : "Will the next neuron fire?",
      steps: firing(hi),
    },
  };
}
const lessons = { en: questions(false), hi: questions(true) };

// Start of “Calcium enters the terminal…” in the published neuron recording.
const calciumCue = 24.208;

export function Example({
  video,
  stop,
  hi,
  openOnMount = false,
  onSwitchLanguage,
}: {
  video: RefObject<HTMLVideoElement | null>;
  stop: () => void;
  hi: boolean;
  openOnMount?: boolean;
  onSwitchLanguage?: () => void;
}) {
  const [bookmark, save] = useState<{ time: number; rate: number } | null>(
    null,
  );
  const [branch, setBranch] = useState<Branch>("blocked");
  const toggleRef = useRef<HTMLButtonElement>(null);
  const lang = hi ? "hi" : "en";
  const { title } = lessons[lang][branch];
  useEffect(() => {
    const player = video.current;
    if (!openOnMount || !player) return;
    function open() {
      if (!player || !player.paused || player.currentTime !== 0) return;
      player.currentTime = calciumCue;
      save({ time: calciumCue, rate: player.playbackRate });
    }
    if (player.readyState >= HTMLMediaElement.HAVE_METADATA) open();
    else player.addEventListener("loadedmetadata", open, { once: true });
    return () => player.removeEventListener("loadedmetadata", open);
  }, [video, openOnMount]);
  useEffect(() => {
    if (!bookmark || !video.current) return;
    const player = video.current;
    const close = () => save(null);
    player.addEventListener("play", close);
    const onSeek = () => {
      if (Math.abs(player.currentTime - bookmark.time) > 0.01) close();
    };
    player.addEventListener("seeking", onSeek);
    return () => {
      player.removeEventListener("play", close);
      player.removeEventListener("seeking", onSeek);
    };
  }, [bookmark, video]);
  useEffect(() => {
    if (!bookmark) return;
    toggleRef.current?.focus({ preventScroll: true });
    toggleRef.current?.scrollIntoView({ block: "start" });
  }, [bookmark, branch]);
  function toggle() {
    const player = video.current;
    if (!player) return;
    if (bookmark) return save(null);
    stop();
    setBranch("blocked");
    save({ time: player.currentTime, rate: player.playbackRate });
  }
  function resume() {
    const player = video.current;
    if (!player || !bookmark) return;
    save(null);
    player.currentTime = bookmark.time;
    player.playbackRate = bookmark.rate;
    player.scrollIntoView({ block: "center" });
    void player.play().catch(() => player.focus());
  }
  return (
    <div className="board-demo" lang={lang}>
      <button
        ref={toggleRef}
        className="demo-toggle"
        data-board-demo
        aria-expanded={!!bookmark}
        onClick={toggle}
      >
        <PenLine size={17} />
        <span>
          <small>{hi ? "निर्देशित उदाहरण" : "Guided board example"}</small>
          {bookmark ? title : lessons[lang].blocked.title}
        </span>
        {bookmark ? <X size={17} /> : <ArrowRight size={17} />}
      </button>
      {bookmark && (
        <PreparedAnswer
          hi={hi}
          branch={branch}
          setBranch={setBranch}
          onSwitchLanguage={onSwitchLanguage}
          resume={
            <button data-board-resume onClick={resume}>
              <Play size={14} />
              {hi ? "वीडियो जारी रखें" : "Resume at"} {clock(bookmark.time)}
            </button>
          }
        />
      )}
    </div>
  );
}

// The same prepared questions also work without a video or a playback bookmark.
export function GuidedTutor({
  hi,
  onFinished,
}: {
  hi: boolean;
  onFinished: () => void;
}) {
  const [branch, setBranch] = useState<Branch>("blocked");
  return (
    <>
      <h2 aria-live="polite">{lessons[hi ? "hi" : "en"][branch].title}</h2>
      <PreparedAnswer
        hi={hi}
        branch={branch}
        setBranch={setBranch}
        onFinished={onFinished}
      />
    </>
  );
}

function PreparedAnswer({
  hi,
  branch,
  setBranch,
  onSwitchLanguage,
  onFinished,
  resume,
}: {
  hi: boolean;
  branch: Branch;
  setBranch: (branch: Branch) => void;
  onSwitchLanguage?: () => void;
  onFinished?: () => void;
  resume?: ReactNode;
}) {
  const lang = hi ? "hi" : "en";
  const { steps } = lessons[lang][branch];
  const [index, select] = useState(0);
  const originalStep = useRef(0);
  const [progress, set] = useState(0);
  const activeStep = useRef<HTMLButtonElement>(null);
  const refocus = useRef(false);
  // The last Next button and a chosen follow-up disappear after activation.
  useLayoutEffect(() => {
    if (!refocus.current) return;
    refocus.current = false;
    activeStep.current?.focus();
  }, [branch, index]);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches)
      return set(1);
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / 1400);
      set(progress);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [branch, index]);
  function follow(next: Branch) {
    // The video view already returns focus to its question toggle.
    refocus.current = !resume;
    if (branch === "blocked") originalStep.current = index;
    select(next === "blocked" ? originalStep.current : 0);
    set(0);
    setBranch(next);
  }
  function pick(i: number) {
    if (i !== index) {
      set(0);
      select(i);
      if (i === steps.length - 1) {
        refocus.current = true;
        onFinished?.();
      }
    }
  }
  return (
    <div className="board-example" data-board-example lang={lang}>
      <Board steps={steps} index={index} progress={progress} lang={lang} />
      <div className="board-tabs">
        {steps.map((s, i) => (
          <button
            key={i}
            data-board-step
            ref={index === i ? activeStep : undefined}
            aria-pressed={index === i}
            onClick={() => pick(i)}
          >
            {i + 1} · {s.heading}
          </button>
        ))}
      </div>
      <p aria-live="polite">{steps[index].say}</p>
      {(resume || index < steps.length - 1) && (
        <div className="board-tabs">
          {resume}
          {index < steps.length - 1 && (
            <button className="board-next" onClick={() => pick(index + 1)}>
              {hi ? "आगे" : "Next step"}
              <ArrowRight size={14} />
            </button>
          )}
        </div>
      )}
      <div className="board-questions">
        <div className="board-questions-heading">
          <strong>{hi ? "अगला सवाल चुनें" : "Choose a follow-up"}</strong>
          {onSwitchLanguage && (
            <button
              data-board-language
              onClick={onSwitchLanguage}
              lang={hi ? "en" : "hi"}
            >
              <Languages />
              {hi ? "English" : "हिन्दी"}
            </button>
          )}
        </div>
        {branches
          .filter((key) => key !== branch)
          .map((key) => (
            <button
              key={key}
              data-board-followup={key === "blocked" ? undefined : key}
              data-board-original={key === "blocked" ? true : undefined}
              onClick={() => follow(key)}
            >
              {key === "blocked" ? <CornerUpLeft /> : <ArrowRight />}
              {lessons[lang][key].title}
            </button>
          ))}
      </div>
      <small>
        {hi
          ? "यह पहले से तैयार उदाहरण है। लाइव सवाल निजी स्टूडियो में उपलब्ध हैं।"
          : "This example is prepared in advance. Live questions are private to Studio."}
      </small>
    </div>
  );
}
