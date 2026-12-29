import {
  useEffect,
  useLayoutEffect,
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
  ArrowUpRight,
  Captions,
  Check,
  ChevronDown,
  ClipboardCheck,
  CircleHelp,
  Download,
  FileText,
  Globe2,
  Images,
  Info,
  Languages,
  Menu,
  Mic,
  PanelLeftClose,
  PanelLeftOpen,
  Play,
  Plus,
  Route,
  Search,
  SearchX,
  Share2,
  X,
} from "lucide-react";
import { BrandMark } from "../../studio/src/studio/WbevShell";
import { Practice, copy, type Question, type QuestionText } from "./practice";
import {
  prompts,
  promptLanguages,
  type PromptLanguage,
} from "./promptLanguages";
import { lengthLabel, useReplay } from "./player";
import { Example } from "./Example";
import { Explore, explorePath } from "./Explore";
import { StudyGuide, notesPath } from "./StudyGuide";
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
  translation: {
    language: "English" | "Hindi";
    captions: string[];
    practice: QuestionText[];
  };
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
  guided,
  notes,
  onComplete,
}: {
  lesson: Lesson;
  next: Lesson;
  start: boolean;
  guided: boolean;
  notes: boolean;
  onComplete: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [cues, setCues] = useState<VTTCue[]>([]);
  const [failed, setFailed] = useState(false);
  const [openBoard, setOpenBoard] = useState(guided);
  const [practicing, setPracticing] = useState(false);
  const [translated, setTranslated] = useState(false);
  const [translationFailed, setTranslationFailed] = useState(false);
  const previousCaptions = useRef(false);
  const { stop, replay, cancelReplay } = useReplay(video);
  const [code] = prompts[lesson.language];
  const { translation } = lesson;
  const [secondCode, secondName] = prompts[translation.language];
  const readingCode = translated ? secondCode : code;
  function switchLanguage() {
    const tracks = video.current?.textTracks;
    if (!tracks?.[1]) return;
    const [original, companion] = [tracks[0], tracks[1]];
    if (translated) {
      companion.mode = "disabled";
      original.mode = previousCaptions.current ? "showing" : "hidden";
    } else {
      previousCaptions.current = original.mode === "showing";
      original.mode = "hidden";
      if (!translationFailed) companion.mode = "showing";
    }
    setTranslated(!translated);
  }
  useEffect(() => {
    const player = video.current!;
    // Track load and error events do not bubble to the React root.
    const element = player.querySelector<HTMLTrackElement>(
      'track[kind="captions"]',
    );
    const companion = player.querySelector<HTMLTrackElement>(
      'track[kind="subtitles"]',
    );
    const subtitleError = () => setTranslationFailed(true);
    companion?.addEventListener("error", subtitleError);
    if (companion?.readyState === HTMLTrackElement.ERROR) subtitleError();
    const loaded = () => {
      const list = element?.track.cues;
      if (list?.length) setCues(Array.from(list) as VTTCue[]);
    };
    element?.addEventListener("load", loaded);
    // Selecting a track from the player's own CC menu also switches the study copy.
    const syncTrack = () => {
      const tracks = player.textTracks;
      if (tracks[1]?.mode === "showing") setTranslated(true);
      else if (tracks[0]?.mode === "showing") setTranslated(false);
    };
    player.textTracks.addEventListener("change", syncTrack);
    syncTrack();
    if (element?.track.mode === "disabled") element.track.mode = "hidden";
    loaded();
    if (start)
      void player.play().catch(() => {
        /* Native controls remain available. */
      });
    return () => {
      element?.removeEventListener("load", loaded);
      companion?.removeEventListener("error", subtitleError);
      player.textTracks.removeEventListener("change", syncTrack);
      player.pause();
    };
  }, [start]);
  return (
    <article className={practicing ? "watch studying" : "watch"}>
      <div className="lesson-tools">
        <a className="back" href="/" aria-label="Gallery">
          <ArrowLeft /> <span>Gallery</span>
        </a>
        <button
          type="button"
          className="action translation-toggle"
          data-translation
          aria-pressed={translated}
          aria-label={
            translation.language + " subtitles, transcript and practice"
          }
          title={translation.language + " subtitles, transcript and practice"}
          onClick={switchLanguage}
        >
          <Languages /> <span lang={secondCode}>{secondName}</span>
          {translated && <Check />}
        </button>
        {lesson.practice?.length > 0 && (
          <button
            className="action practice-toggle"
            lang={readingCode}
            data-practice-toggle
            aria-expanded={practicing}
            aria-controls="practice"
            onClick={() => {
              stop();
              setOpenBoard(false);
              setPracticing(!practicing);
            }}
          >
            {practicing ? <X /> : <ClipboardCheck />}
            {copy[readingCode].practice}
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
              onError={(event) => {
                if (event.target === event.currentTarget) setFailed(true);
              }}
            >
              {lesson.captioned && (
                <track
                  kind="captions"
                  src={media(lesson, "vtt")}
                  srcLang={code}
                  label={lesson.language}
                />
              )}
              <track
                kind="subtitles"
                src={media(lesson, secondCode + ".vtt")}
                srcLang={secondCode}
                label={secondName}
              />
            </video>
          </div>
          {lesson.slug === "neurons" && !failed && !practicing && (
            <>
              <StudyGuide
                video={video}
                stop={stop}
                hi={translated}
                expanded={notes}
              />
              <Example
                video={video}
                stop={stop}
                hi={translated}
                openOnMount={openBoard}
                onSwitchLanguage={switchLanguage}
              />
            </>
          )}
          {translated && (
            <p role="status" className="study-language">
              <Languages />
              {translationFailed
                ? "Subtitles couldn’t load. You can still read the translated transcript and practice questions."
                : lesson.language +
                  " audio with " +
                  translation.language +
                  " subtitles and practice"}
            </p>
          )}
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
                {cues.map((cue, index) => (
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
                    <span>
                      {cue.text}
                      {translated && (
                        <span lang={secondCode} className="translated-line">
                          {translation.captions[index]}
                        </span>
                      )}
                    </span>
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
            translations={translated ? translation.practice : undefined}
            language={readingCode}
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
  useLayoutEffect(() => {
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

const guidedPath = "/lesson/neurons#guided";
const judgeUrl = import.meta.env.VITE_JUDGE_URL;
const judgeEnd = import.meta.env.VITE_JUDGE_END
  ? Date.parse(import.meta.env.VITE_JUDGE_END)
  : Infinity;
const showDemo = import.meta.env.VITE_SHOWCASE_DEMO === "1";

function JudgeLink() {
  const [expired, setExpired] = useState(() => Date.now() >= judgeEnd);
  useEffect(() => {
    if (expired || !Number.isFinite(judgeEnd)) return;
    let timer: number;
    function checkTime() {
      window.clearTimeout(timer);
      const remaining = judgeEnd - Date.now();
      if (remaining <= 0) setExpired(true);
      else
        timer = window.setTimeout(checkTime, Math.min(remaining, 86_400_000));
    }
    checkTime();
    window.addEventListener("pageshow", checkTime);
    document.addEventListener("visibilitychange", checkTime);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("pageshow", checkTime);
      document.removeEventListener("visibilitychange", checkTime);
    };
  }, [expired]);
  if (expired) return null;
  // A background tab can defer its timer until after this click arrives.
  function guard(event: MouseEvent) {
    if (Date.now() >= judgeEnd) {
      event.preventDefault();
      setExpired(true);
    }
  }
  return (
    <a
      className="judge-link"
      href={judgeUrl}
      rel="noopener noreferrer"
      target="_blank"
      onClick={guard}
      onAuxClick={guard}
    >
      Judge sign in <ArrowUpRight />
    </a>
  );
}

function Welcome({
  onPreview,
  onDemo,
}: {
  onPreview: () => void;
  onDemo: () => void;
}) {
  return (
    <section
      className={showDemo ? "welcome showcase" : "welcome"}
      aria-label="Explore Chalk AI"
    >
      <div className="welcome-copy">
        <h2>
          {showDemo ? (
            <>
              Learn anything <em>visually.</em>
            </>
          ) : (
            "See an idea take shape"
          )}
        </h2>
        <p>
          {showDemo
            ? "Turn a question into a whiteboard lesson. Pause anywhere and ask Live tutor to draw the answer."
            : "Follow a signal between neurons, then explain it back in English or Hindi."}
        </p>
        <div className="welcome-actions">
          <a href={explorePath} className="explore-link">
            <Route /> Explore Chalk
          </a>
          {judgeUrl && <JudgeLink />}
        </div>
      </div>
      {showDemo && (
        <button
          type="button"
          className="demo-cover"
          aria-label="Watch Chalk AI demo in Hindi with English subtitles"
          aria-haspopup="dialog"
          onClick={onDemo}
        >
          <img src="/demo-cover.jpg" width="1280" height="720" alt="" />
          <span>
            <Play fill="currentColor" /> Watch demo <time>2:44</time>
          </span>
        </button>
      )}
      <div className="welcome-links">
        <button type="button" data-short-tour onClick={onPreview}>
          <Play fill="currentColor" /> Lesson preview <span>15s</span>
        </button>
        <a href={notesPath}>
          <FileText /> Study notes
        </a>
        <a href={guidedPath}>
          Try the guided board <ArrowRight />
        </a>
      </div>
    </section>
  );
}

function readPath() {
  return (
    location.pathname +
    (location.hash === "#ask" ||
    location.pathname + location.hash === explorePath ||
    location.pathname + location.hash === notesPath ||
    location.pathname + location.hash === guidedPath
      ? location.hash
      : "")
  );
}

function StudioGallery({ lessons }: { lessons: Lesson[] }) {
  const [path, setPath] = useState(readPath);
  const [completed, setCompleted] = useState(new Set<string>());
  const [query, setQuery] = useState("");
  const [language, setLanguage] = useState("");
  const [promptLanguage, setPromptLanguage] =
    useState<PromptLanguage>("English");
  const [collapsed, setCollapsed] = useState(false);
  const [popup, setPopup] = useState<
    "menu" | "about" | "preview" | "demo" | null
  >(null);
  const [toast, setToast] = useState(0);
  const main = useRef<HTMLElement>(null);
  const demoVideo = useRef<HTMLVideoElement>(null);
  const jumpToLessons = useRef(false);
  const guided = path === guidedPath;
  const exploring = path === explorePath;
  const selected = lessons.find((l) => urlFor(l) === path.split("#")[0]);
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
      setPath(readPath());
      setPopup(null);
      setToast(0);
    };
    read();
    window.addEventListener("popstate", read);
    return () => window.removeEventListener("popstate", read);
  }, []);
  function showLessons() {
    const heading =
      main.current?.querySelector<HTMLElement>(".library-head h1");
    heading?.focus({ preventScroll: true });
    heading?.scrollIntoView({ block: "start" });
  }
  useLayoutEffect(() => {
    document.title =
      (exploring
        ? "Explore Chalk"
        : (selected?.title ?? (chat ? "New chat" : "Gallery"))) + " · Chalk AI";
    if (path === "/" && jumpToLessons.current) showLessons();
    else main.current?.scrollTo(0, 0);
    jumpToLessons.current = false;
    if (chat) main.current?.querySelector("textarea")?.focus();
  }, [path, selected, chat, exploring]);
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
      a.target === "_blank" ||
      e.ctrlKey ||
      e.shiftKey ||
      e.altKey ||
      e.metaKey ||
      e.button !== 0 ||
      a.origin !== location.origin
    )
      return;
    e.preventDefault();
    // Let the menu return focus before moving it into the selected page.
    a.closest("dialog")?.close();
    const to = a.pathname + a.hash;
    setStart(
      to.startsWith("/lesson/") &&
        to !== guidedPath &&
        to !== notesPath &&
        to !== explorePath,
    );
    if (to !== path) history.pushState(null, "", to);
    setPopup(null);
    setToast(0);
    setPath(to);
    if (to !== "/#ask") main.current?.focus({ preventScroll: true });
    if (to === "/") {
      clear();
      // The logo opens the introduction. Gallery actions go straight to the cards.
      if (a.classList.contains("brand")) main.current?.scrollTo(0, 0);
      else if (path === "/") showLessons();
      else jumpToLessons.current = true;
    }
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
        <a
          className="nav-link"
          href={explorePath}
          aria-label="Explore Chalk"
          aria-current={exploring ? "page" : undefined}
          title="Explore Chalk"
        >
          <Route />
          <span>Explore Chalk</span>
        </a>
      </nav>
      <section className="shortcuts scrollbar-thin">
        <h2>Lessons</h2>
        {lessons.map((l) => (
          <a
            key={l.slug}
            href={urlFor(l)}
            aria-current={!exploring && l === selected ? "page" : undefined}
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
        {path === "/" && (
          <a className="browse-lessons" href="/" aria-label="Browse lessons">
            <Images /> Gallery
          </a>
        )}
        <button
          className="icon"
          aria-label="Open navigation"
          onClick={() => setPopup("menu")}
        >
          <Menu />
        </button>
      </header>
      <main ref={main} tabIndex={-1} className="scrollbar-thin">
        {exploring && selected ? (
          <Explore />
        ) : selected ? (
          <LessonView
            key={path}
            guided={guided}
            notes={path === notesPath}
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
            <a href={notesPath} className="note-entry">
              <FileText />
              Explore sample PDF notes
              <ArrowRight />
            </a>
          </div>
        ) : (
          <section className="library">
            <Welcome
              onPreview={() => setPopup("preview")}
              onDemo={() => setPopup("demo")}
            />
            <header className="library-head">
              <div>
                <h1 tabIndex={-1}>Gallery</h1>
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
            <div className="toast-actions">
              <a href="/">
                Explore Gallery <ArrowRight />
              </a>
              {judgeUrl && <JudgeLink />}
            </div>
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
          label={
            popup === "about"
              ? "About Chalk AI"
              : popup === "preview"
                ? "Lesson preview"
                : popup === "demo"
                  ? "Chalk AI demo"
                  : "Navigation"
          }
        >
          {popup === "demo" ? (
            <div className="tour feature-film">
              <h2>Chalk AI in action</h2>
              <video
                ref={demoVideo}
                aria-label="Chalk AI demo"
                controls
                autoPlay
                playsInline
                poster="/demo-cover.jpg"
                src="/demo.mp4"
              >
                <track
                  default
                  kind="subtitles"
                  label="English"
                  srcLang="en"
                  src="/demo.vtt"
                />
              </video>
              <div className="demo-info">
                <p>Hindi narration · English subtitles</p>
                <a
                  href="/demo.mp4"
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() => demoVideo.current?.pause()}
                  onAuxClick={(event) => {
                    if (event.button === 1) demoVideo.current?.pause();
                  }}
                >
                  Open video <ArrowUpRight />
                </a>
              </div>
            </div>
          ) : popup === "preview" ? (
            <div className="tour">
              <h2>Why is the sky blue?</h2>
              <video
                aria-label="15-second whiteboard preview"
                controls
                autoPlay
                playsInline
                src="/preview.mp4"
              >
                <track
                  default
                  kind="captions"
                  label="English"
                  srcLang="en"
                  src="/preview.vtt"
                />
              </video>
              <p>
                Next, pause a neuron lesson and explore a prepared answer one
                step at a time.
              </p>
              <a href={guidedPath}>
                Try the guided board <ArrowRight />
              </a>
            </div>
          ) : popup === "menu" ? (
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
                Use the language button beside Practice for translated subtitles
                and questions. Open the transcript to read each line in both
                languages. The voice and board stay in the original language.
              </p>
              <p>
                Choose Practice above a lesson to answer two questions in its
                language. Replay the part that explains each answer and try any
                you missed. Progress clears when you refresh or leave the site.
              </p>
              <p>
                Sarvam Bulbul narrates each lesson. Chalk uses word timings from
                Sarvam Saaras to reveal drawings as you hear them.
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
