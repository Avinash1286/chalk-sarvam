import {
  useEffect,
  useRef,
  useState,
  type MouseEvent,
  type ReactNode,
} from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Captions,
  Check,
  ChevronDown,
  ClipboardCheck,
  CircleHelp,
  Download,
  Globe2,
  Images,
  Info,
  Menu,
  Mic,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Plus,
  Search,
  SearchX,
  Share2,
  X,
} from "lucide-react";
import { BrandMark } from "../../studio/src/studio/WbevShell";
import { Practice, copy, type Question } from "./practice";
import {
  prompts,
  promptLanguages,
  type PromptLanguage,
} from "./promptLanguages";
import { lengthLabel, useReplay } from "./player";
import "./gallery.css";
import "./practice.css";

type Lesson = {
  slug: string;
  title: string;
  language: "English" | "Hindi" | "Bengali" | "Marathi" | "Tamil" | "Telugu";
  native: string;
  seconds: number;
  topic: string;
  captioned: boolean;
  practice: Question[];
};

const urlFor = (item: Lesson) => "/lesson/" + item.slug;
const media = (item: Lesson, ext: string) => "/media/" + item.slug + "." + ext;

function Share({ path, label }: { path: string; label: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 2200);
    return () => clearTimeout(timer);
  }, [copied]);
  async function copy() {
    const address = new URL(path, location.origin).href;
    try {
      await navigator.clipboard.writeText(address);
      setCopied(true);
    } catch {
      window.prompt("Copy this link", address);
    }
  }
  return (
    <button className="action" onClick={copy} aria-live="polite">
      {copied ? <Check /> : <Share2 />}
      {copied ? "Link copied" : label}
    </button>
  );
}

function LessonView({
  lesson,
  next,
  start,
  onComplete,
}: {
  lesson: Lesson;
  next: Lesson;
  start: boolean;
  onComplete: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [cues, setCues] = useState<VTTCue[]>([]);
  const [failed, setFailed] = useState(false);
  const [practicing, setPracticing] = useState(false);
  const { stop, replay, cancelReplay } = useReplay(video);
  const [code] = prompts[lesson.language];
  useEffect(() => {
    const player = video.current!;
    // A track's native load event does not bubble to the React root.
    const element = player.querySelector("track");
    const loaded = () => {
      const list = element?.track.cues;
      if (list?.length) setCues(Array.from(list) as VTTCue[]);
    };
    element?.addEventListener("load", loaded);
    if (element?.track.mode === "disabled") element.track.mode = "hidden";
    loaded();
    if (start)
      void player.play().catch(() => {
        /* Native controls remain available. */
      });
    return () => {
      element?.removeEventListener("load", loaded);
      player.pause();
    };
  }, [start]);
  return (
    <article className={practicing ? "watch studying" : "watch"}>
      <div className="lesson-tools">
        <a className="back" href="/">
          <ArrowLeft /> Gallery
        </a>
        {lesson.practice?.length > 0 && (
          <button
            className="action practice-toggle"
            lang={code}
            data-practice-toggle
            aria-expanded={practicing}
            aria-controls="practice"
            onClick={() => {
              stop();
              setPracticing(!practicing);
            }}
          >
            {practicing ? <X /> : <ClipboardCheck />}
            {copy[code].practice}
            <span>{lesson.practice.length}</span>
          </button>
        )}
      </div>
      <div className="study-layout">
        <div className="lesson-media">
          <div className="film">
            <video
              ref={video}
              aria-label={lesson.title}
              src={media(lesson, "mp4")}
              controls
              playsInline
              preload="metadata"
              poster={media(lesson, "jpg")}
              onError={() => setFailed(true)}
            >
              {lesson.captioned && (
                <track
                  kind="captions"
                  src={media(lesson, "vtt")}
                  srcLang={code}
                  label={lesson.language}
                />
              )}
            </video>
          </div>
          {failed && (
            <p role="alert">
              The video could not load. Try refreshing or download the MP4
              below.
            </p>
          )}
          <header className="lesson-title">
            <div>
              <h1>{lesson.title}</h1>
              <p>
                {lesson.language} · {lesson.topic} ·{" "}
                {lengthLabel(lesson.seconds)}
              </p>
            </div>
            <div className="actions">
              <Share path={urlFor(lesson)} label="Share" />
              <a
                className="action primary"
                href={media(lesson, "mp4")}
                download
              >
                <Download />
                Download MP4
              </a>
            </div>
          </header>
          {cues.length > 0 && (
            <details>
              <summary>
                <Captions />
                Transcript <ChevronDown />
              </summary>
              <div className="transcript" lang={code}>
                {cues.map((cue) => (
                  <button
                    key={cue.startTime}
                    onClick={() => {
                      const v = video.current;
                      if (!v) return;
                      cancelReplay();
                      v.currentTime = cue.startTime;
                      void v.play().catch(() => v.focus());
                    }}
                  >
                    <time>{lengthLabel(cue.startTime)}</time>
                    {cue.text}
                  </button>
                ))}
              </div>
            </details>
          )}
          <p className="footnote">
            AI-generated lesson. Diagrams are simplified and may contain errors
            in the labels. Use the narration and captions as a guide.
          </p>
        </div>
        {lesson.practice?.length > 0 && (
          <Practice
            questions={lesson.practice}
            language={code}
            open={practicing}
            stop={stop}
            replay={replay}
            onComplete={onComplete}
          />
        )}
      </div>
      <a className="next" href={urlFor(next)}>
        <img src={media(next, "jpg")} alt="" />
        <span>
          <small>Up next · {next.language}</small>
          {next.title}
        </span>
        <ArrowRight />
      </a>
    </article>
  );
}

function Card({ lesson, completed }: { lesson: Lesson; completed: boolean }) {
  return (
    <a className="lesson" data-lesson={lesson.slug} href={urlFor(lesson)}>
      <div className="poster">
        <img src={media(lesson, "jpg")} width="640" height="360" alt="" />
        {completed && (
          <span className="practiced" lang={prompts[lesson.language][0]}>
            <Check />
            {copy[prompts[lesson.language][0]].done}
          </span>
        )}
        <time>{lengthLabel(lesson.seconds)}</time>
      </div>
      <div className="caption">
        <div>
          <h2>{lesson.title}</h2>
          <p>
            <span lang={prompts[lesson.language][0]}>{lesson.native}</span>
            <span className="dot" />
            {lesson.topic}
          </p>
        </div>
        <span className="play">
          <Play fill="currentColor" />
        </span>
      </div>
    </a>
  );
}

function Composer({
  notify,
  expanded,
  selected,
  onSelect,
  available,
}: {
  notify: () => void;
  expanded: boolean;
  selected: PromptLanguage;
  onSelect: (language: PromptLanguage) => void;
  available: string[];
}) {
  const [value, setValue] = useState("");
  const [code, native, placeholder] = prompts[selected];
  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        notify();
      }}
    >
      <textarea
        aria-label="Ask a question"
        rows={expanded ? 3 : 1}
        lang={code}
        dir={code === "ur" ? "rtl" : "auto"}
        placeholder={placeholder}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            notify();
          }
        }}
      />
      <div className="ask-actions">
        <label className="prompt-language">
          <Globe2 />
          <span lang={code}>{native}</span>
          <ChevronDown />
          <select
            aria-label="Prompt language"
            value={selected}
            onChange={(e) => onSelect(e.target.value as PromptLanguage)}
          >
            {[true, false].map((playable) => (
              <optgroup
                key={String(playable)}
                label={playable ? "With sample lessons" : "Prompt preview only"}
              >
                {promptLanguages
                  .filter((name) => available.includes(name) === playable)
                  .map((name) => (
                    <option key={name} value={name}>
                      {name === prompts[name][1]
                        ? name
                        : name + " · " + prompts[name][1]}
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
        </label>
        <button
          className="icon"
          type="button"
          onClick={notify}
          aria-label="Voice input"
          title="Voice input"
        >
          <Mic />
        </button>
        <button
          className="icon primary"
          type="submit"
          aria-label="Generate video"
          title="Generate video"
        >
          <ArrowUp />
        </button>
      </div>
    </form>
  );
}

function Popup({
  children,
  onClose,
  label,
}: {
  children: ReactNode;
  onClose: () => void;
  label: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = dialog.current!;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      aria-label={label}
      onCancel={onClose}
      onClick={(e) => {
        if (e.target === dialog.current) onClose();
      }}
    >
      <div className="panel">
        <button className="icon close" onClick={onClose} aria-label="Close">
          <X />
        </button>
        {children}
      </div>
    </dialog>
  );
}

function StudioGallery({ lessons }: { lessons: Lesson[] }) {
  const [path, setPath] = useState(location.pathname);
  const [completed, setCompleted] = useState(new Set<string>());
  const [query, setQuery] = useState("");
  const [language, setLanguage] = useState("");
  const [promptLanguage, setPromptLanguage] =
    useState<PromptLanguage>("English");
  const [collapsed, setCollapsed] = useState(false);
  const [popup, setPopup] = useState<"menu" | "about" | null>(null);
  const [toast, setToast] = useState(0);
  const main = useRef<HTMLElement>(null);
  const selected = lessons.find((l) => urlFor(l) === path);
  const [start, setStart] = useState(false);
  const chat = path === "/#ask";
  const languages = [...new Set(lessons.map((l) => l.language))].sort();
  const samples = lessons.filter(
    (lesson) => lesson.language === promptLanguage,
  );
  const composerProps = {
    notify: () => setToast((t) => t + 1),
    selected: promptLanguage,
    onSelect: setPromptLanguage,
    available: languages,
  };
  const filtered = lessons.filter(
    (l) =>
      (!language || language === l.language) &&
      [l.title, l.native, l.language, l.topic].some((t) =>
        t.toLowerCase().includes(query.trim().toLowerCase()),
      ),
  );
  useEffect(() => {
    const read = () => {
      setStart(false);
      setPath(location.pathname + (location.hash === "#ask" ? "#ask" : ""));
      setPopup(null);
      setToast(0);
    };
    read();
    window.addEventListener("popstate", read);
    return () => window.removeEventListener("popstate", read);
  }, []);
  useEffect(() => {
    document.title =
      (selected?.title ?? (chat ? "New chat" : "Gallery")) + " · Chalk AI";
    main.current?.scrollTo(0, 0);
    if (chat) main.current?.querySelector("textarea")?.focus();
  }, [path, selected, chat]);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(0), 7500);
    const close = (e: KeyboardEvent) => {
      if (e.key === "Escape") setToast(0);
    };
    window.addEventListener("keydown", close);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("keydown", close);
    };
  }, [toast]);
  function clear() {
    setLanguage("");
    setQuery("");
  }
  function navigate(e: MouseEvent) {
    const a = (e.target as Element).closest("a");
    if (
      !a ||
      a.hasAttribute("download") ||
      e.ctrlKey ||
      e.shiftKey ||
      e.altKey ||
      e.metaKey ||
      e.button !== 0 ||
      a.origin !== location.origin
    )
      return;
    e.preventDefault();
    const to = a.pathname + a.hash;
    setStart(to.startsWith("/lesson/"));
    if (to !== path) history.pushState(null, "", to);
    setPopup(null);
    setToast(0);
    setPath(to);
    if (to === "/") {
      clear();
      main.current?.scrollTo(0, 0);
    }
    if (to !== "/#ask") main.current?.focus({ preventScroll: true });
  }
  const nav = (
    <>
      <nav aria-label="Studio">
        <a
          className="nav-link"
          href="/#ask"
          aria-label="New chat"
          aria-current={chat ? "page" : undefined}
          title="New chat"
        >
          <Plus />
          <span>New chat</span>
        </a>
        <a
          className="nav-link"
          href="/"
          aria-label="Gallery"
          aria-current={path === "/" ? "page" : undefined}
          title="Gallery"
        >
          <Images />
          <span>Gallery</span>
          <small>{lessons.length}</small>
        </a>
      </nav>
      <section className="shortcuts scrollbar-thin">
        <h2>Lessons</h2>
        {lessons.map((l) => (
          <a
            key={l.slug}
            href={urlFor(l)}
            aria-current={l === selected ? "page" : undefined}
          >
            <span>{l.title}</span>
            <Play />
          </a>
        ))}
      </section>
      <div className="base">
        <button
          className="action"
          onClick={() => setPopup("about")}
          title="About Chalk AI"
        >
          <CircleHelp />
          <span>About Chalk AI</span>
        </button>
      </div>
    </>
  );
  const brand = (
    <a className="brand" href="/" aria-label="Chalk AI">
      <BrandMark size={32} />
      <span>Chalk AI</span>
    </a>
  );
  return (
    <div className={"shell" + (collapsed ? " compact" : "")} onClick={navigate}>
      <aside>
        <header>
          {brand}
          <button
            className="icon"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={() => setCollapsed(!collapsed)}
          >
            {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
          </button>
        </header>
        {nav}
      </aside>
      <header className="mobile">
        {brand}
        <button
          className="icon"
          aria-label="Open navigation"
          onClick={() => setPopup("menu")}
        >
          <Menu />
        </button>
      </header>
      <main ref={main} tabIndex={-1} className="scrollbar-thin">
        {selected ? (
          <LessonView
            key={selected.slug}
            start={start}
            lesson={selected}
            next={lessons[(lessons.indexOf(selected) + 1) % lessons.length]}
            onComplete={() =>
              setCompleted((prev) => new Set(prev).add(selected.slug))
            }
          />
        ) : chat ? (
          <div className="chat">
            <BrandMark size={76} />
            <h1>What should Chalk AI make clear?</h1>
            <p>Explore a question through drawings and narration.</p>
            <Composer {...composerProps} expanded />
            <p aria-live="polite">
              {samples.length
                ? "Generation is private for now. Watch a lesson in " +
                  promptLanguage +
                  "."
                : promptLanguage +
                  " is a prompt preview only. Generation is private. Try an English lesson below."}
            </p>
            <div className="actions">
              {(samples.length
                ? samples
                : lessons.filter((l) => l.language === "English")
              ).map((l) => (
                <a className="action" href={urlFor(l)} key={l.slug}>
                  <Play />
                  {l.title}
                </a>
              ))}
            </div>
          </div>
        ) : (
          <section className="library">
            <header className="library-head">
              <div>
                <h1>Gallery</h1>
                <p>
                  {lessons.length} whiteboard lessons in {languages.length}{" "}
                  languages
                </p>
              </div>
              <div className="filters">
                <label>
                  <Search />
                  <input
                    aria-label="Search lessons"
                    value={query}
                    type="search"
                    placeholder="Search lessons"
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </label>
                <label>
                  <Globe2 />
                  <select
                    value={language}
                    aria-label="Filter by language"
                    onChange={(e) => setLanguage(e.target.value)}
                  >
                    <option value="">All languages</option>
                    {languages.map((lang) => (
                      <option key={lang}>{lang}</option>
                    ))}
                  </select>
                  <ChevronDown />
                </label>
              </div>
            </header>
            {path !== "/" && (
              <p role="alert">
                That lesson isn’t available. Explore the gallery below.
              </p>
            )}
            <div className="cards">
              {filtered.map((l) => (
                <Card
                  lesson={l}
                  key={l.slug}
                  completed={completed.has(l.slug)}
                />
              ))}
            </div>
            {!filtered.length && (
              <div className="empty">
                <SearchX />
                <h2>No matching lessons</h2>
                <button className="action" onClick={clear}>
                  Clear filters
                </button>
              </div>
            )}
          </section>
        )}
      </main>
      {!selected && !chat && (
        <footer>
          <Composer {...composerProps} expanded={false} />
        </footer>
      )}
      {toast > 0 && (
        <div className="toast" key={toast} role="status">
          <Info />
          <div>
            <strong>
              Video generation is currently unavailable to the public.
            </strong>
            <a href="/">
              Explore Gallery <ArrowRight />
            </a>
          </div>
          <button
            className="icon"
            aria-label="Dismiss"
            onClick={() => setToast(0)}
          >
            <X />
          </button>
        </div>
      )}
      {popup && (
        <Popup
          key={popup}
          onClose={() => setPopup(null)}
          label={popup === "about" ? "About Chalk AI" : "Navigation"}
        >
          {popup === "menu" ? (
            <>
              {brand}
              {nav}
            </>
          ) : (
            <div className="about">
              <BrandMark size={48} />
              <h2>About Chalk AI</h2>
              <p>
                Watch the whiteboard fill in as you listen. Pause, replay a
                tricky step or open the transcript to jump to a particular
                explanation.
              </p>
              <p>
                Choose Practice above a lesson to answer two questions in its
                language. Replay the part that explains each answer and try any
                you missed. Progress clears when you refresh or leave the site.
              </p>
              <p>
                Sarvam 105B plans each lesson. Bulbul voices it, and Saaras
                times each drawing to the words you hear.
              </p>
              <p>
                These AI-generated examples can contain mistakes. Creating new
                lessons is currently private.
              </p>
              <Share path="/" label="Share gallery" />
            </div>
          )}
        </Popup>
      )}
    </div>
  );
}

const root = createRoot(document.getElementById("root")!);
root.render(<p className="empty">Loading lessons…</p>);
fetch("/media/catalog.json", { credentials: "omit" })
  .then((response) => {
    if (!response.ok) throw new Error("Gallery unavailable");
    return response.json();
  })
  .then((lessons: Lesson[]) => {
    if (!Array.isArray(lessons) || !lessons.length)
      throw new Error("No lessons");
    root.render(<StudioGallery lessons={lessons} />);
  })
  .catch(() =>
    root.render(
      <div className="empty" role="alert">
        <h1>Couldn’t load the gallery</h1>
        <button className="action" onClick={() => location.reload()}>
          Try again
        </button>
      </div>,
    ),
  );
