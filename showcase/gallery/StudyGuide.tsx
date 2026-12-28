import { useState, type RefObject } from "react";
import { ChevronDown, FileText, BookOpen, Play } from "lucide-react";
import { lengthLabel } from "./player";
import "./guide.css";

// Start of the recorded English phrase for each concept. If subtitles are
// unavailable the four sections stay playable. Chrome checks these against VTT.
const pages = [
  [
    {
      start: 3.573,
      title: "An impulse travels down the axon",
      hi: "संकेत ऐक्सॉन से आगे जाता है",
    },
    {
      start: 12.79,
      title: "Why the gap matters",
      hi: "दो कोशिकाओं के बीच की दूरी",
    },
  ],
  [
    { start: 24.208, title: "Calcium triggers release", hi: "कैल्शियम की भूमिका" },
    {
      start: 48.115,
      title: "The next neuron combines inputs",
      hi: "अगली कोशिका कई संकेतों को जोड़ती है",
    },
  ],
];

export const notesPath = "/lesson/neurons#notes";

export function StudyGuide({
  video,
  stop,
  hi,
  expanded,
}: {
  video: RefObject<HTMLVideoElement | null>;
  stop: () => void;
  hi: boolean;
  expanded: boolean;
}) {
  const [open, setOpen] = useState(expanded);
  return (
    <section className="note-guide" lang={hi ? "hi" : "en"}>
      <button
        type="button"
        data-guide-toggle
        className="note-toggle"
        aria-expanded={open}
        aria-controls="note-pages"
        onClick={() => setOpen(!open)}
      >
        <FileText />
        <span>{hi ? "अध्ययन नोट्स" : "Study notes"}</span>
        <small>{hi ? "अंग्रेज़ी PDF · 2 पन्ने" : "English PDF · 2 pages"}</small>
        <ChevronDown />
      </button>
      <div id="note-pages" hidden={!open}>
        <p>
          {hi
            ? "इस पाठ के लिए तैयार किए गए नोट्स पढ़ें। कोई विचार चुनकर उसका चित्र देखें।"
            : "A curated companion to this recording. Pick an idea to watch it take shape."}
        </p>
        <NoteChapters hi={hi} stop={stop} video={video} />
        <p>
          {hi
            ? "नीचे दिए गए बोर्ड पर कैल्शियम का असर देखें या अभ्यास के सवाल हल करें।"
            : "Try the guided board below to see what happens if calcium can’t get in, or choose Practice above."}
        </p>
      </div>
    </section>
  );
}

export function NoteChapters({
  hi,
  stop,
  video,
}: {
  hi: boolean;
  stop: () => void;
  video: RefObject<HTMLVideoElement | null>;
}) {
  function jump(start: number) {
    const v = video.current;
    if (!v) return;
    stop();
    v.currentTime = start;
    v.scrollIntoView({ block: "nearest" });
    void v.play().catch(() => v.focus());
  }
  return (
    <div className="note-pages">
      {pages.map((items, index) => (
        <div className="note-page" key={index}>
          <a
            href={"/neurons-study-notes.pdf#page=" + (index + 1)}
            target="_blank"
            rel="noopener noreferrer"
            onClick={stop}
          >
            <BookOpen />
            {hi ? "PDF पढ़ें · पन्ना " : "Open PDF · Page "}
            {index + 1}
          </a>
          {items.map(({ start, title, hi: label }) => (
            <button type="button" key={start} onClick={() => jump(start)}>
              <Play fill="currentColor" />
              <time>{lengthLabel(start)}</time>
              {hi ? label : title}
            </button>
          ))}
        </div>
      ))}
    </div>
  );
}
