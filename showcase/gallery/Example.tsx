import { useState, useEffect, useRef, type RefObject } from "react";
import { PenLine, Play, X, ArrowRight } from "lucide-react";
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
const lessons = { en: illustration(false), hi: illustration(true) };

export function Example({
  video,
  stop,
  hi,
}: {
  video: RefObject<HTMLVideoElement | null>;
  stop: () => void;
  hi: boolean;
}) {
  const [bookmark, save] = useState<{ time: number; rate: number } | null>(
    null,
  );
  const [index, select] = useState(0);
  const [progress, set] = useState(0);
  const ref = useRef<HTMLDivElement>(null);
  const lang = hi ? "hi" : "en";
  const steps = lessons[lang];
  useEffect(() => {
    if (!bookmark || !video.current) return;
    const player = video.current;
    const close = () => save(null);
    player.addEventListener("play", close);
    player.addEventListener("seeking", close);
    ref.current?.scrollIntoView({ block: "nearest" });
    return () => {
      player.removeEventListener("play", close);
      player.removeEventListener("seeking", close);
    };
  }, [bookmark, video]);
  useEffect(() => {
    if (!bookmark) return;
    let frame = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / 1400);
      set(progress);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [bookmark, index]);
  function pick(i: number) {
    if (i !== index) {
      set(0);
      select(i);
    }
  }
  function toggle() {
    const player = video.current;
    if (!player) return;
    if (bookmark) return save(null);
    stop();
    select(0);
    set(0);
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
        className="demo-toggle"
        data-board-demo
        aria-expanded={!!bookmark}
        onClick={toggle}
      >
        <PenLine size={17} />
        <span>
          <small>{hi ? "निर्देशित उदाहरण" : "Guided board example"}</small>
          {hi
            ? "अगर कैल्शियम अंदर न आ पाए तो क्या होगा?"
            : "What if calcium can’t get in?"}
        </span>
        {bookmark ? <X size={17} /> : <ArrowRight size={17} />}
      </button>
      {bookmark && (
        <div className="board-example" data-board-example ref={ref} lang={lang}>
          <Board steps={steps} index={index} progress={progress} lang={lang} />
          <div className="board-tabs">
            {steps.map((s, i) => (
              <button
                key={i}
                data-board-step
                aria-pressed={index === i}
                onClick={() => pick(i)}
              >
                {i + 1} · {s.heading}
              </button>
            ))}
          </div>
          <p aria-live="polite">{steps[index].say}</p>
          <div className="board-tabs">
            <button data-board-resume onClick={resume}>
              <Play size={14} />
              {hi ? "वीडियो जारी रखें" : "Resume at"} {clock(bookmark.time)}
            </button>
            {index < 2 && (
              <button className="board-next" onClick={() => pick(index + 1)}>
                {hi ? "आगे" : "Next step"}
                <ArrowRight size={14} />
              </button>
            )}
          </div>
          <small>
            {hi
              ? "यह पहले से तैयार उदाहरण है। लाइव सवाल निजी स्टूडियो में उपलब्ध हैं।"
              : "This example is prepared in advance. Live questions are private to Studio."}
          </small>
        </div>
      )}
    </div>
  );
}
