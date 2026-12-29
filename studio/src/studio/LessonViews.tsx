import { useId, useLayoutEffect, useRef, type ReactNode } from "react";
import { MonitorPlay, PenLine } from "lucide-react";
import "./lessonViews.css";

// Keep the lesson mounted beneath the board. Only undo isolation owned by
// this view so exiting the nested fullscreen fallback can't unlock Studio.
function isolateStudio(lesson: HTMLElement) {
  const hidden = new Set<HTMLElement>();
  function hideSiblings() {
    for (
      let branch = lesson;
      branch.parentElement && branch.parentElement !== document.body;
      branch = branch.parentElement
    ) {
      for (const node of Array.from(branch.parentElement.children)) {
        if (node instanceof HTMLElement && node !== branch && !node.inert) {
          hidden.add(node);
          node.inert = true;
          node.setAttribute("data-lesson-underlay", "");
        }
      }
    }
  }
  const observer = new MutationObserver(hideSiblings);
  for (
    let parent = lesson.parentElement;
    parent && parent !== document.body;
    parent = parent.parentElement
  )
    observer.observe(parent, { childList: true });
  hideSiblings();
  return () => {
    observer.disconnect();
    for (const node of hidden) {
      node.inert = false;
      node.removeAttribute("data-lesson-underlay");
    }
  };
}

export function LessonViews({
  video,
  tutor,
  asking,
  canAsk,
  switchView,
}: {
  video: ReactNode;
  tutor: ReactNode;
  asking: boolean;
  canAsk: boolean;
  switchView: (ask: boolean) => void;
}) {
  const id = useId();
  const videoTab = useRef<HTMLButtonElement>(null);
  const tutorTab = useRef<HTMLButtonElement>(null);
  const lesson = useRef<HTMLDivElement>(null);
  const board = useRef<HTMLDivElement>(null);
  const lastView = useRef(asking);
  useLayoutEffect(() => {
    if (lastView.current && !asking)
      videoTab.current?.focus({ preventScroll: true });
    lastView.current = asking;
    if (!asking || !lesson.current) return;
    if (!board.current?.contains(document.activeElement))
      board.current?.focus({ preventScroll: true });
    return isolateStudio(lesson.current);
  }, [asking]);
  useLayoutEffect(() => {
    // Mobile keyboards shrink the visible viewport even when 100dvh stays put.
    const screen = window.visualViewport;
    const panel = board.current;
    if (!asking || !screen || !panel) return;
    const fit = () => {
      if (screen.scale !== 1) return;
      panel.style.setProperty("--board-height", `${screen.height}px`);
      panel.style.setProperty("--board-top", `${screen.offsetTop}px`);
    };
    fit();
    screen.addEventListener("resize", fit);
    screen.addEventListener("scroll", fit);
    return () => {
      screen.removeEventListener("resize", fit);
      screen.removeEventListener("scroll", fit);
      panel.style.removeProperty("--board-height");
      panel.style.removeProperty("--board-top");
    };
  }, [asking]);
  return (
    <div ref={lesson} className="lesson-views">
      <div
        className="lesson-switch"
        role="tablist"
        aria-label="Lesson view"
        data-tutor={asking}
        aria-hidden={asking}
        inert={asking}
        onKeyDown={(event) => {
          if (event.altKey || event.ctrlKey || event.metaKey) return;
          const key = event.key;
          if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(key)) return;
          event.preventDefault();
          const next = key === "End" || (key !== "Home" && !asking);
          if (next && !canAsk) return;
          (next ? tutorTab : videoTab).current?.focus();
          if (next !== asking) switchView(next);
        }}
      >
        <button
          ref={videoTab}
          id={id + "-video-tab"}
          type="button"
          role="tab"
          aria-selected={!asking}
          aria-controls={id + "-video"}
          tabIndex={asking ? -1 : 0}
          onClick={() => asking && switchView(false)}
        >
          <MonitorPlay size={17} aria-hidden />
          Video
        </button>
        <button
          ref={tutorTab}
          id={id + "-tutor-tab"}
          type="button"
          role="tab"
          aria-selected={asking}
          aria-controls={id + "-tutor"}
          tabIndex={asking ? 0 : -1}
          disabled={!canAsk && !asking}
          onClick={() => !asking && switchView(true)}
        >
          <PenLine size={16} aria-hidden />
          Live tutor
        </button>
      </div>
      {/* Preserve the same media element, scroll position and Excalidraw viewport. */}
      <div className="lesson-panels">
        <div
          id={id + "-video"}
          role="tabpanel"
          aria-labelledby={id + "-video-tab"}
          aria-hidden={asking}
          inert={asking}
          className="lesson-panel lesson-video"
        >
          {video}
        </div>
        <div
          ref={board}
          tabIndex={-1}
          id={id + "-tutor"}
          role="tabpanel"
          aria-labelledby={id + "-tutor-tab"}
          aria-hidden={!asking}
          inert={!asking}
          className="lesson-panel lesson-tutor"
        >
          {tutor}
        </div>
      </div>
    </div>
  );
}
