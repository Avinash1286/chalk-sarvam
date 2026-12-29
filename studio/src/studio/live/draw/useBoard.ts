import { useLayoutEffect, useRef, useState } from "react";
import type { Cue, Region } from "../moment";
import type { LiveSound } from "../sound";
import {
  answerNotes,
  illustrate,
  startOutline,
  stream,
  type Exchange,
} from "../turn";
import { historyAt, remember, type LessonSession } from "../lesson";
import type {
  BoardHandle,
  BoardSelection,
  Frame,
  Plan,
  Step,
} from "./Canvas.jsx";
import type { VoiceCommand } from "./turnGate";
import {
  archive,
  atMoment,
  interrupted,
  teachingStyle,
  turnPage,
  type Drawing,
  type Trail,
} from "./boardMemory";

export const speeds = [0.75, 1, 1.25, 1.5, 1.75, 2];
function preferredSpeed() {
  try {
    const n = Number(localStorage.getItem("chalk-board-speed"));
    if (speeds.includes(n)) return n;
  } catch {
    /* The board also works without browser storage. */
  }
  return 1;
}

const blank: Frame = { index: -1, f: 0 };
export type DrawingProps = {
  session: LessonSession;
  jobId: string;
  cue: Cue;
  sound: LiveSound;
};

export function useBoard({ session, jobId, cue, sound }: DrawingProps) {
  const drawing = useRef<BoardHandle>(null);
  const selection = useRef<BoardSelection | null>(null);
  const [region, point] = useState<Region>();
  const [draft, setDraft] = useState("");
  const [question, setQuestion] = useState("");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [frame, setFrame] = useState(blank);
  const [trail, setTrail] = useState<Trail>({ back: [], forward: [] });
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [voiceLine, setVoiceLine] = useState("");
  const [notice, notify] = useState("");
  const [sources, setSources] = useState("");
  const [paused, setPaused] = useState(false);
  const [speed, setSpeed] = useState(preferredSpeed);
  const [muted, setMuted] = useState(false);
  const rate = useRef(speed);
  const active = useRef<AbortController | null>(null);
  const resume = useRef<(() => void) | null>(null);
  const audio = useRef<(string | undefined)[]>([]);
  const incomplete = useRef<Exchange | null>(null);
  const boardAt = useRef<number | null>(null);

  // A selected region belongs to the paused frame. Don't send ink drawn at a
  // later moment as context after a rewind, even if the question is still open.
  const moment = useRef(cue.atMs);
  useLayoutEffect(() => {
    if (moment.current === cue.atMs) return;
    moment.current = cue.atMs;
    showLesson();
  }, [cue.atMs]);

  function stop() {
    active.current?.abort();
    active.current = null;
    resume.current?.();
    sound.stop();
    rate.current = speed;
    setPaused(false);
    setVoiceLine("");
    setBusy(false);
    setWaiting(false);
  }

  useLayoutEffect(() => {
    const hide = () => {
      if (document.hidden && active.current) stop();
    };
    document.addEventListener("visibilitychange", hide);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      active.current?.abort();
      resume.current?.();
      sound.stop();
      sound.setRate(1);
      sound.setMuted(false);
    };
  }, [sound]);

  function changeSpeed(n: number) {
    if (!speeds.includes(n)) return;
    setSpeed(n);
    if (!paused) rate.current = n;
    sound.setRate(n);
    try {
      localStorage.setItem("chalk-board-speed", String(n));
    } catch {
      /* optional */
    }
  }

  function mute() {
    sound.setMuted(!muted);
    setMuted(!muted);
  }

  function pause(value: boolean) {
    if (!active.current) return;
    rate.current = value ? 0 : speed;
    if (value) sound.pause();
    else {
      resume.current?.();
      sound.resume();
    }
    setPaused(value);
  }

  // A phrase may arrive while the learner is inspecting the last stroke.
  // Block before changing either the current caption or the visible scene.
  function waitForResume() {
    return new Promise<void>((resolve) => {
      resume.current = () => {
        resume.current = null;
        resolve();
      };
    });
  }

  function begin() {
    stop();
    const turn = new AbortController();
    active.current = turn;
    sound.setRate(speed);
    sound.setMuted(muted);
    setBusy(true);
    setEditing(false);
    notify("");
    return turn.signal;
  }

  async function play(
    step: Step,
    i: number,
    pcm: string | undefined,
    signal: AbortSignal,
    lead = 0,
  ) {
    if (signal.aborted) return;
    const advance = (f: number) => {
      if (!signal.aborted) setFrame({ index: i, f: lead + (1 - lead) * f });
    };
    advance(0);
    if (pcm) {
      setVoiceLine(step.say);
      try {
        await sound.play(pcm, advance);
        return;
      } catch {
        if (signal.aborted) return;
      } finally {
        if (!signal.aborted) setVoiceLine("");
      }
    }
    notify("Audio unavailable. Follow the drawing and text.");
    await illustrate(step, signal, advance, () => rate.current);
  }

  // Like Drawlive, replay uses only this turn's speech and its frozen base.
  async function replay(index?: number) {
    if (!plan || editing || (index !== undefined && !plan.steps[index])) return;
    const signal = begin();
    try {
      await sound.unlock().catch(() => {});
      if (signal.aborted) return;
      if (!rate.current) await waitForResume();
      if (signal.aborted) return;
      if (plan.still) setPlan({ ...plan, still: undefined });
      const end = index === undefined ? plan.steps.length : index + 1;
      for (let i = index ?? 0; i < end && !signal.aborted; i++) {
        if (!rate.current) await waitForResume();
        await play(plan.steps[i], i, audio.current[i], signal);
      }
      if (!signal.aborted && index === undefined && incomplete.current)
        incomplete.current = interrupted(question, plan.steps);
    } finally {
      if (!signal.aborted) stop();
    }
  }

  function command(action: VoiceCommand) {
    if (action === "replay") void replay();
    else if (action === "pause") pause(true);
    else if (action === "resume") {
      if (active.current) pause(false);
      else void replay();
    } else
      changeSpeed(
        Math.min(
          2,
          Math.max(0.75, speed + (action === "faster" ? 0.25 : -0.25)),
        ),
      );
  }

  function clearDrawing() {
    boardAt.current = null;
    setEditing(false);
    setPlan(null);
    setFrame(blank);
    setSources("");
    setQuestion("");
    notify("");
    point(undefined);
    selection.current = null;
    incomplete.current = null;
    audio.current = [];
  }

  function capture(still = drawing.current?.snapshot("")): Drawing | null {
    if (!plan || boardAt.current === null) return null;
    return {
      plan: { ...plan, still },
      frame,
      question,
      atMs: boardAt.current,
      audio: audio.current,
      sources,
      notes: session.notes.slice(),
      pending: incomplete.current,
    };
  }

  function navigate(direction: keyof Trail) {
    const next = turnPage(trail, direction, capture());
    if (!next) return;
    stop();
    clearDrawing();
    setTrail(next.trail);
    const { page } = next;
    // Branching from here must not feed later answers into the next question.
    session.notes = page.notes.slice();
    incomplete.current = page.pending;
    boardAt.current = page.atMs;
    audio.current = page.audio;
    setFrame(page.frame);
    setQuestion(page.question);
    setSources(page.sources);
    setPlan(page.plan);
  }

  function showLesson() {
    const page = capture();
    stop();
    setTrail(atMoment(trail, page, cue.atMs));
    if (page?.pending && page.atMs <= cue.atMs)
      remember(session, { ...page.pending, atMs: page.atMs });
    session.notes = session.notes.filter((note) => note.atMs <= cue.atMs);
    clearDrawing();
  }

  function forget() {
    stop();
    clearDrawing();
    setDraft("");
    setTrail({ back: [], forward: [] });
    session.notes.length = 0;
  }

  async function ask(input: string, keepDraft = false) {
    const text = input.trim();
    if (!text) return;
    if (text.length > 600) {
      notify("Please shorten the question to 600 characters.");
      setDraft(text);
      return;
    }
    // Capture only ink already visible when the new question interrupts a turn.
    // Keep the full snapshot in this tab. Only the compact inventory goes out.
    const base = plan
      ? drawing.current?.snapshot(text, selection.current)
      : null;
    const page = capture(base);
    const signal = begin();
    const pending = incomplete.current;
    const history = historyAt(session, cue.atMs, pending);
    const next: Plan = { turnId: crypto.randomUUID(), steps: [] };
    let finishOutline: (() => number) | undefined;
    async function finishStep(pcm?: string) {
      const i = next.steps.length - 1;
      audio.current[i] = pcm;
      const lead = finishOutline?.() ?? 0;
      finishOutline = undefined;
      await play(next.steps[i], i, pcm, signal, lead);
      if (!signal.aborted) incomplete.current = interrupted(text, next.steps);
    }
    setWaiting(true);
    if (!keepDraft) setDraft("");
    try {
      const spoken = await sound.unlock().then(
        () => true,
        () => false,
      );
      if (signal.aborted) return;
      for await (const item of stream<Step>(
        jobId,
        {
          ...history,
          question: text,
          atMs: cue.atMs,
          language: cue.language,
          level: "auto",
          intent: "ask",
          canvas: true,
          style: teachingStyle(text, cue.heading),
          spoken,
          region: !plan && moment.current === cue.atMs ? region?.id : undefined,
          board: base?.context,
        },
        signal,
      )) {
        if (signal.aborted) return;
        if (!rate.current) await waitForResume();
        if (signal.aborted) return;
        if (item.type === "step") {
          const i = next.steps.length;
          if (!i) {
            setTrail({ back: archive(trail.back, page), forward: [] });
            if (pending && page)
              remember(session, { ...pending, atMs: page.atMs });
            point(undefined);
            boardAt.current = cue.atMs;
            next.base = item.step.extend === false ? null : base;
            next.title = item.step.title || item.step.heading || cue.heading;
            selection.current = null;
            audio.current = [];
            setQuestion(text);
            setSources("");
            setWaiting(false);
            incomplete.current = interrupted(text, []);
          }
          next.steps.push(item.step);
          setPlan({ ...next, steps: [...next.steps] });
          setFrame({ index: i, f: 0 });
          if (!i && item.audioPending) {
            finishOutline = startOutline(
              signal,
              (f) => setFrame({ index: 0, f }),
              () => rate.current,
            );
          } else if (!item.audioPending) await finishStep(item.pcm);
        } else if (item.type === "audio") {
          await finishStep(item.pcm);
        } else if (item.type === "done") {
          incomplete.current = null;
          remember(session, {
            question: text,
            answer: next.steps
              .map((step) => step.say)
              .join(" ")
              .slice(0, 1700),
            atMs: cue.atMs,
          });
          setSources(answerNotes(item));
        }
      }
    } catch {
      if (signal.aborted) return;
      if (!next.steps.length) {
        setDraft((typed) => typed || text);
        notify("Chalk couldn’t reach the tutor. Your video is still paused.");
      } else {
        // If the stream ended between a drawing and its voice packet, the
        // step is already available. Finish its strokes at reading speed.
        if (audio.current.length < next.steps.length) {
          if (!rate.current) await waitForResume();
          if (signal.aborted) return;
          await finishStep();
          if (signal.aborted) return;
        }
        notify("This answer stopped early. You can ask a follow-up.");
      }
    } finally {
      finishOutline?.();
      if (!signal.aborted) stop();
    }
  }

  return {
    drawing,
    selection,
    region,
    point,
    draft,
    setDraft,
    question,
    plan,
    frame,
    canGoBack: !!trail.back.length,
    canGoForward: !!trail.forward.length,
    goBack: () => navigate("back"),
    goForward: () => navigate("forward"),
    showLesson,
    editing,
    setEditing,
    busy,
    waiting,
    speaking: muted || paused ? "" : voiceLine,
    notice,
    notify,
    sources,
    paused,
    speed,
    muted,
    changeSpeed,
    mute,
    pause,
    stop,
    replay,
    command,
    forget,
    ask,
  };
}
