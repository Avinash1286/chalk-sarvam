import {
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  ArrowUp,
  AudioLines,
  Check,
  ChevronDown,
  Maximize,
  Minimize,
  Pause,
  Play,
  Square,
  X,
  ChevronLeft,
  ChevronRight,
  VolumeX,
  RotateCcw,
} from "lucide-react";
import { BrandMark } from "../../WbevShell";
import { Point } from "../Point";
import { clock } from "../moment";
import { describePart } from "../pointTargets";
import type { TeachBackResult } from "../teachBack";
import Canvas from "./Canvas.jsx";
import {
  BoardPractice,
  practiceKinds,
  type PracticeHandle,
  type PracticeKind,
} from "./BoardPractice";
import { ExplainBack, type ExplainHandle } from "./ExplainBack";
import { Quiz, type QuizHandle } from "./Quiz";
import { isVideoCommand } from "./turnGate";
import { tutorAction, tutorCopy } from "./tutorCommands";
import { useBoard, speeds, type DrawingProps } from "./useBoard";
import { useVoice } from "./useVoice";
import { useClassroomFullscreen } from "./useClassroomFullscreen";
import "@fontsource-variable/dm-sans";
import "@fontsource/caveat/latin-700.css";
import "./draw.css";

type Activity = "quiz" | "teach" | PracticeKind;
const practiceNames = {
  tap: "Point it out",
  edge: "Find an edge",
  connect: "Connect the labels",
};

export default function DrawTutor(
  props: DrawingProps & {
    active: boolean;
    video: HTMLVideoElement;
    leave: (resume: boolean) => void;
    onTeachBack?: (result: TeachBackResult) => void;
  },
) {
  const { active, video, cue, session, jobId, sound, leave, onTeachBack } =
    props;
  const board = useBoard(props);
  const { plan, frame, busy, paused, editing, region } = board;
  const [ready, setReady] = useState(false);
  const [tools, setTools] = useState(false);
  const [captions, setCaptions] = useState(false);
  const [activity, setActivity] = useState<Activity | null>(null);
  const [parkedQuiz, setParkedQuiz] = useState(false);
  const { root, full, toggle, exit } = useClassroomFullscreen(active);
  const quizRef = useRef<QuizHandle>(null);
  const practiceRef = useRef<PracticeHandle>(null);
  const explainRef = useRef<ExplainHandle>(null);
  const input = useRef<HTMLInputElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const spoken = plan?.steps[frame.index]?.say;
  const copy = tutorCopy(cue.language);
  const time = clock(cue.atMs / 1000);
  const kinds = useMemo(() => practiceKinds(cue), [cue]);
  const voice = useVoice({
    jobId,
    language: cue.language,
    atMs: cue.atMs,
    sound,
    speaking: board.speaking,
    busy,
    onQuestion: (text) => send(text, true),
    onInterrupt: board.stop,
    onCommand: (action) => {
      if (!activity) board.command(action);
    },
    onResumeVideo: () => returnToVideo(true),
    onNotice: board.notify,
  });
  const listening = voice.state !== "off";
  const onBoard = !activity || activity === "teach";
  const showText = captions || board.muted || !!board.notice || paused;
  const suspend = useEffectEvent(() => {
    voice.stop();
    board.stop();
    board.setEditing(false);
    setTools(false);
    setParkedQuiz(false);
    setActivity(null);
  });
  useLayoutEffect(() => {
    if (!active) suspend();
  }, [active]);
  useEffect(() => {
    if (active && window.matchMedia("(pointer: fine)").matches) focusInput();
  }, [active, cue.atMs]);
  const escape = useEffectEvent((e: KeyboardEvent) => {
    if (e.key !== "Escape" || e.defaultPrevented || e.isComposing) return;
    e.preventDefault();
    if (tools) {
      setTools(false);
      menu.current?.querySelector("button")?.focus();
    } else if (editing) board.setEditing(false);
    else if (activity) closeActivity();
    else returnToVideo(false);
  });
  useEffect(() => {
    if (!active) return;
    const outside = (e: Event) => {
      if (!menu.current?.contains(e.target as Node)) setTools(false);
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [active]);

  function returnToVideo(resume: boolean) {
    voice.stop();
    board.stop();
    exit();
    leave(resume);
  }
  function closeActivity() {
    setActivity(null);
  }
  function revealDrawing() {
    // A clarification keeps the checked answer and remaining questions local.
    // Only explicit completion, dismissal or a new lesson discards the round.
    if (activity === "quiz") setParkedQuiz(true);
    closeActivity();
  }
  function explain(text: string) {
    revealDrawing();
    void board.ask(text, true);
  }
  function start(kind: Activity) {
    board.stop();
    board.notify("");
    board.setEditing(false);
    if (kind === "quiz") setParkedQuiz(false);
    else if (activity === "quiz") setParkedQuiz(true);
    setActivity(kind);
    if (document.activeElement === input.current) input.current?.blur();
  }
  function route(action: NonNullable<ReturnType<typeof tutorAction>>) {
    setTools(false);
    if (action === "close") return closeActivity();
    if (action === "back" || action === "forward" || action === "lesson") {
      revealDrawing();
      if (action === "lesson") board.showLesson();
      else if (action === "back" && board.canGoBack) board.goBack();
      else if (action === "forward" && board.canGoForward) board.goForward();
      else board.notify("There’s no other drawing in that direction.");
      return;
    }
    if (action === "teach" && !onTeachBack) {
      board.notify("Teach back is available once the video is complete.");
      return;
    }
    if (action !== "teach" && action !== "quiz" && !kinds.includes(action)) {
      board.notify(
        "This frame doesn’t have the details for that exercise. Try a quiz instead.",
      );
      return;
    }
    start(action);
  }
  function send(raw: string, handsFree = false) {
    const text = raw.trim();
    if (!active || !ready || !text) return;
    // Free the board from the on-screen keyboard while the answer is drawn.
    if (!handsFree && window.matchMedia("(pointer: coarse)").matches)
      input.current?.blur();
    if (isVideoCommand(text)) {
      if (!handsFree) board.setDraft("");
      return returnToVideo(true);
    }
    const action = tutorAction(text);
    if (
      action ||
      (activity === "quiz" && quizRef.current?.respond(text)) ||
      practiceRef.current?.respond(text) ||
      explainRef.current?.respond(text, handsFree)
    ) {
      if (!handsFree) board.setDraft("");
      if (action) route(action);
      return;
    }
    revealDrawing();
    void board.ask(text, handsFree);
  }
  function focusInput() {
    input.current?.focus({ preventScroll: true });
  }
  function pickLabel(text: string, id: string) {
    if (busy) board.pause(true);
    board.selection.current = { id, text };
    board.point(undefined);
    board.setDraft("Can you explain “" + text + "” here?");
    focusInput();
  }
  function tool(label: string, run: () => void) {
    return (
      <button
        key={label}
        type="button"
        onClick={() => {
          setTools(false);
          run();
        }}
      >
        {label}
      </button>
    );
  }

  return (
    <section
      ref={root}
      aria-label="Live tutor"
      className="chalk-draw"
      aria-hidden={!active}
      inert={!active}
    >
      <div className="dl-board">
        <header className="dl-bar">
          <button
            type="button"
            className="dl-brand"
            aria-label="Return to paused video"
            title="Return to paused video"
            onClick={() => returnToVideo(false)}
          >
            <BrandMark size={42} />
          </button>
          <div ref={menu} className="dl-tools">
            <button
              type="button"
              className="dl-title"
              aria-label="Board tools"
              title="Board tools"
              aria-expanded={tools}
              onClick={() => setTools(!tools)}
            >
              Live tutor <ChevronDown size={15} />
            </button>
            {tools && (
              <div className="dl-menu" role="group" aria-label="Board actions">
                {activity && tool("Back to board", closeActivity)}
                {kinds.map((kind) =>
                  tool(practiceNames[kind], () => start(kind)),
                )}
                {activity !== "quiz" &&
                  tool(parkedQuiz ? "Return to quiz" : "Try a quiz", () =>
                    start("quiz"),
                  )}
                {onTeachBack && tool("Teach back", () => start("teach"))}
                {plan && tool("Show lesson frame", () => route("lesson"))}
                {board.canGoBack &&
                  tool("Previous drawing", () => route("back"))}
                {board.canGoForward &&
                  tool("Next drawing", () => route("forward"))}
                {plan && !activity && !editing && (
                  <>
                    {!busy &&
                      tool("Edit drawing", () => board.setEditing(true))}
                    {tool("Replay", () => void board.replay())}
                  </>
                )}
                <hr />
                <label>
                  Speed
                  <select
                    aria-label="Speech and drawing speed"
                    value={board.speed}
                    onChange={(e) => board.changeSpeed(Number(e.target.value))}
                  >
                    {speeds.map((v) => (
                      <option key={v} value={v}>
                        {v}×
                      </option>
                    ))}
                  </select>
                </label>
                {tool(
                  board.muted ? "Unmute narration" : "Mute narration",
                  board.mute,
                )}
                {tool(captions ? "Hide captions" : "Show captions", () =>
                  setCaptions(!captions),
                )}
                {(plan || session.notes.length > 0 || board.canGoBack) &&
                  tool("Forget questions", () => {
                    setParkedQuiz(false);
                    closeActivity();
                    board.forget();
                  })}
              </div>
            )}
          </div>
          <button
            type="button"
            className="dl-continue"
            aria-label={"Resume video at " + time}
            onClick={() => returnToVideo(true)}
          >
            <Play fill="currentColor" size={20} />
            <span>
              Resume<span className="dl-long"> video at</span> {time}
            </span>
          </button>
          <button
            type="button"
            className="dl-full"
            aria-label={full ? "Exit fullscreen" : "Fullscreen classroom"}
            title={full ? "Exit fullscreen" : "Fullscreen classroom"}
            onClick={() => void toggle()}
          >
            {full ? <Minimize /> : <Maximize />}
          </button>
        </header>

        <div className="dl-stage">
          {/* Leave the drawing engine mounted so a quiz cannot erase the learner's edits. */}
          <div
            className="dl-ink"
            aria-hidden={!plan || !onBoard}
            inert={!plan || !onBoard || !!activity}
          >
            <Canvas
              plan={plan}
              frame={frame}
              editing={editing}
              ready={setReady}
              onLabel={pickLabel}
              boardRef={board.drawing}
              lang={cue.language}
            />
          </div>
          {active && onBoard && !plan && (
            <div className="drawing-wait" lang={cue.language}>
              {!activity && (
                <div className="dl-intro">
                  <h1>{copy.heading}</h1>
                  <p>
                    {cue.regions.length ? copy.hint : cue.heading || cue.title}
                  </p>
                </div>
              )}
              <Point
                key={cue.atMs}
                video={video}
                regions={cue.regions}
                selected={region}
                onSelect={
                  activity
                    ? undefined
                    : (part) => {
                        board.point(part);
                        board.selection.current = null;
                        if (part) focusInput();
                      }
                }
              />
              {!activity &&
                !busy &&
                (region ? (
                  <button
                    type="button"
                    className="dl-focus"
                    aria-label="Clear focus"
                    onClick={() => board.point(undefined)}
                  >
                    {region.label || describePart(region)} <X size={16} />
                  </button>
                ) : (
                  <button
                    type="button"
                    className="dl-practice"
                    onClick={() =>
                      start(parkedQuiz ? "quiz" : kinds[0] || "quiz")
                    }
                  >
                    {parkedQuiz
                      ? "Return to quiz"
                      : kinds.length
                        ? copy.practice
                        : "Try a quiz"}{" "}
                    <ChevronRight size={18} />
                  </button>
                ))}
            </div>
          )}
          {active && (activity === "quiz" || parkedQuiz) && (
            <div hidden={activity !== "quiz"}>
              <Quiz
                jobId={jobId}
                atMs={cue.atMs}
                language={cue.language}
                quizRef={quizRef}
                onExplain={explain}
                onClose={closeActivity}
              />
            </div>
          )}
          {active &&
            activity &&
            activity !== "quiz" &&
            activity !== "teach" && (
              <BoardPractice
                kind={activity}
                cue={cue}
                video={video}
                practiceRef={practiceRef}
                onExplain={explain}
                onClose={closeActivity}
              />
            )}
        </div>
        {active && activity === "teach" && (
          <ExplainBack
            jobId={jobId}
            cue={cue}
            visible={active}
            session={session}
            explainRef={explainRef}
            onClose={closeActivity}
            onResult={onTeachBack}
            onExplain={explain}
            onRevise={(text) => {
              board.setDraft(text);
              focusInput();
            }}
          />
        )}
        {!activity && (
          <div className="dl-reading">
            <span className="sr-only" dir="auto">
              {board.question}
            </span>
            {spoken && (
              <div
                lang={cue.language}
                dir="auto"
                role="status"
                className={showText ? "dl-caption" : "sr-only"}
                key={frame.index}
              >
                {spoken}
              </div>
            )}
            {board.sources && <small>{board.sources}</small>}
            {(busy || editing || (plan && !board.notice)) && (
              <div className="dl-controls">
                {editing ? (
                  <button type="button" onClick={() => board.setEditing(false)}>
                    <Check size={18} />
                    Done editing
                  </button>
                ) : busy ? (
                  <>
                    {board.waiting ? (
                      <span role="status" className="dl-waiting">
                        Planning the drawing…
                      </span>
                    ) : (
                      <button
                        type="button"
                        aria-label={paused ? "Resume answer" : "Pause answer"}
                        onClick={() => board.pause(!paused)}
                      >
                        {paused ? <Play size={16} /> : <Pause size={16} />}
                      </button>
                    )}
                    <button
                      type="button"
                      aria-label="Stop answer"
                      onClick={board.stop}
                    >
                      <Square fill="currentColor" size={13} />
                    </button>
                  </>
                ) : (
                  <>
                    {board.canGoBack && (
                      <button
                        type="button"
                        aria-label="Go back one drawing"
                        onClick={board.goBack}
                      >
                        <ChevronLeft size={18} />
                      </button>
                    )}
                    <button
                      type="button"
                      aria-label="Replay answer"
                      title="Replay answer"
                      onClick={() => void board.replay()}
                    >
                      <RotateCcw size={16} />
                    </button>
                    <button type="button" onClick={() => start("quiz")}>
                      {parkedQuiz ? "Return to quiz" : "Quiz me"}
                    </button>
                    {board.canGoForward && (
                      <button
                        type="button"
                        aria-label="Go ahead one drawing"
                        onClick={board.goForward}
                      >
                        <ChevronRight size={18} />
                      </button>
                    )}
                  </>
                )}
                {board.muted && (
                  <button
                    type="button"
                    aria-label="Turn on sound"
                    onClick={board.mute}
                  >
                    <VolumeX size={17} />
                  </button>
                )}
              </div>
            )}
          </div>
        )}
        {board.notice && (
          <div className="dl-note" role="status">
            {board.notice}
            <button
              type="button"
              aria-label="Dismiss message"
              onClick={() => board.notify("")}
            >
              <X size={15} />
            </button>
          </div>
        )}
        {listening && (voice.partial || voice.state === "connecting") && (
          <div className="dl-heard" role="status" dir="auto">
            {voice.partial || "Connecting…"}
          </div>
        )}
        <form
          className="dl-ask"
          onSubmit={(e) => {
            e.preventDefault();
            send(board.draft);
          }}
        >
          <input
            ref={input}
            aria-label="Ask about this moment"
            placeholder={copy.input}
            lang={cue.language}
            dir="auto"
            autoComplete="off"
            enterKeyHint="send"
            maxLength={600}
            value={board.draft}
            onChange={(e) => board.setDraft(e.target.value)}
          />
          <button
            type="button"
            className="dl-voice"
            aria-label={listening ? "Stop listening" : "Start voice"}
            title={listening ? "Stop listening" : "Start voice"}
            aria-pressed={listening}
            disabled={!ready}
            onClick={() => {
              if (!listening) board.setEditing(false);
              voice.toggle();
            }}
          >
            <AudioLines />
            <span>{listening ? "Listening" : "Voice"}</span>
          </button>
          <button
            className="dl-send"
            aria-label="Send question"
            type="submit"
            disabled={!ready || !board.draft.trim()}
          >
            <ArrowUp strokeWidth={2.5} />
          </button>
        </form>
      </div>
    </section>
  );
}
