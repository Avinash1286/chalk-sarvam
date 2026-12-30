import {
  useCallback,
  useState,
  useEffect,
  useRef,
  type FormEvent,
} from "react";
import {
  ArrowRight,
  ArrowUp,
  Loader2,
  Clock3,
  Languages,
  Menu,
  Trash2,
} from "lucide-react";
import { Sidebar, BrandMark, type StudioView } from "./WbevShell";
import { ChatView, GalleryView } from "./WbevViews";
import { initialModel, legacyModel } from "./models";
import { Dictation, useDictation } from "./Dictation";
import { SelectMenu } from "./SelectMenu";
import {
  changePreference,
  SettingsPage,
  lengthLabel,
  unavailable,
} from "./SettingsPage";
import {
  applyDetail,
  detailInterval,
  nextDetailDelay,
  openingBufferEvent,
  preparePlayback,
  type SubmittedPlayback,
} from "./playback";
import { warmHls } from "./hls";
import { isActive as active } from "./jobPresentation";
import {
  bootstrap,
  restoreSession,
  login,
  logout,
  ApiError,
  request as api,
  type AuthMode,
  type VideoJob,
  type Preferences,
  library,
  detail as loadJob,
  submit,
  type Create,
} from "./api";
import {
  Attachment,
  AttachButton,
  NotesDialog,
  useAnalysisProgress,
  type Notes,
} from "./Notes";
import { ContinueNotes } from "./StudyChapters";
import { StudyOptions } from "./StudyOptions";
import {
  attachNotes,
  defaultQuestion,
  prepareStudy,
  restoreNotes,
  type StudyNotes,
} from "./study";
import { Paths } from "./Paths";
import { Progress } from "./Progress";
import { StudyMemory, type Jump } from "./Memory";
import "./wbev.css";

type Session = Awaited<ReturnType<typeof bootstrap>>;
const viewLabels: Record<StudioView, [string, string]> = {
  chat: ["Chalk AI studio", "Create a visual explanation"],
  gallery: ["Gallery", "Browse finished explainers"],
  settings: ["Settings", "Defaults, images and narration"],
  paths: ["Learning paths", "Choose your next chapter"],
  progress: ["My learning", "Review and continue"],
};
export default function Studio() {
  const startup = useRef<ReturnType<typeof restoreSession> | undefined>(
    undefined,
  );
  const [session, setSession] = useState<Session>(),
    [mode, setMode] = useState<AuthMode>(),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(true);
  useEffect(() => {
    let alive = true;
    const expired = () => {
      setSession(undefined);
      setError("");
    };
    window.addEventListener("chalk-expired", expired);
    startup.current ??= restoreSession();
    startup.current
      .then(({ mode, session, message }) => {
        if (!alive) return;
        setMode(mode);
        setSession(session);
        setError(message);
      })
      .catch(() => {
        if (alive) setError("We couldn’t connect to Studio.");
      })
      .finally(() => {
        startup.current = undefined;
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
      window.removeEventListener("chalk-expired", expired);
    };
  }, []);
  if (session && mode) {
    const onLogout = () =>
      void logout(mode).catch(() =>
        setError("Sign-out could not be completed. Reload and try again."),
      );
    return (
      <>
        <Workspace key={session.user.id} {...session} onLogout={onLogout} />
        {error && (
          <p role="alert" className="fixed top-4 left-4 bg-card p-3">
            {error}
          </p>
        )}
      </>
    );
  }
  return (
    <main className="grid min-h-dvh place-content-center justify-items-center gap-5 px-4 py-8">
      <BrandMark size={92} />
      <h1 className="text-3xl font-bold">Chalk AI</h1>
      {loading ? (
        <div role="status">
          <Loader2 className="animate-spin" aria-hidden="true" />
          <span className="sr-only">Opening Studio…</span>
        </div>
      ) : mode === "cognito" ? (
        <div className="flex w-72 flex-col gap-5 text-center">
          <p className="text-sm leading-relaxed text-muted-foreground">
            Sign in to open your private lesson library.
          </p>
          <button
            className="flex items-center justify-center gap-2 rounded-full bg-primary px-6 py-3 font-medium text-primary-foreground transition-colors hover:bg-primary/90"
            type="button"
            onClick={() => location.assign("/v1/auth/start")}
          >
            Continue to sign in
            <ArrowRight className="size-4" aria-hidden="true" />
          </button>
        </div>
      ) : mode === "local" ? (
        <form
          className="flex w-72 flex-col gap-4"
          onSubmit={async (event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            setLoading(true);
            setError("");
            try {
              setSession(
                await login(
                  String(data.get("username")),
                  String(data.get("password")),
                ),
              );
            } catch (e) {
              setError(
                e instanceof ApiError && [401, 422].includes(e.status)
                  ? "Check your username and password."
                  : e instanceof ApiError && e.status === 429
                    ? "Wait a minute before trying again."
                    : "Could not reach Studio. Try again.",
              );
            } finally {
              setLoading(false);
            }
          }}
        >
          <label className="text-sm font-medium">
            Username
            <input
              className="mt-1 block w-full rounded-xl border bg-card px-3 py-2.5"
              name="username"
              autoComplete="username"
              required
              maxLength={48}
            />
          </label>
          <label className="text-sm font-medium">
            Password
            <input
              className="mt-1 block w-full rounded-xl border bg-card px-3 py-2.5"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={256}
            />
          </label>
          <button
            className="rounded-full bg-primary text-primary-foreground px-6 py-3"
            type="submit"
          >
            Sign in
          </button>
        </form>
      ) : null}
      {error && (
        <div className="w-72 text-center text-sm leading-relaxed">
          <p role="alert" className="text-destructive">
            {error}
          </p>
          {!mode && (
            <button
              type="button"
              className="mt-3 min-h-11 rounded-full border px-6 font-medium hover:bg-accent"
              onClick={() => location.reload()}
            >
              Try again
            </button>
          )}
        </div>
      )}
    </main>
  );
}
type Pending = { key: string; body: Create; resume?: string };
function Workspace({
  user,
  settings,
  config,
  onLogout,
}: Session & { onLogout: () => void }) {
  const storageKey = "chalk:" + user.id;
  const [defaults, setDefaults] = useState(() => ({
    ...settings,
    // Only a saved Settings choice overrides the current server default.
    model: initialModel(config, settings.model ?? null),
  }));
  const [pending, setPending] = useState<Pending | null>(() =>
    JSON.parse(sessionStorage.getItem(storageKey) || "null"),
  );
  // Never change the request body associated with an uncertain submission.
  const model =
    pending && !pending.resume
      ? (pending.body.model ?? legacyModel)
      : defaults.model;
  const [draft, setDraft] = useState<Preferences>(() => {
    if (!pending || pending.resume) return defaults;
    const {
      topic: _topic,
      study: _study,
      model: _model,
      ...saved
    } = pending.body;
    return {
      revision: settings.revision,
      ...saved,
      language: saved.language ?? "en-IN",
    };
  });
  const [topic, setTopic] = useState(pending?.body.topic || "");
  const [notes, setNotes] = useState<StudyNotes | null>(() =>
    restoreNotes(pending?.body.study),
  );
  const [notesDialog, setNotesDialog] = useState<{
    initial: Notes | null;
    review?: boolean;
  } | null>(null);
  const request = { ...draft, topic };
  const [pathVisit, setPathVisit] = useState<{
    id: string;
    chapter?: number;
    job?: string;
  }>();
  const [jump, setJump] = useState<Jump | null>(null);
  const [view, setView] = useState<StudioView>("chat"),
    [collapsed, setCollapsed] = useState(false),
    [mobileOpen, setMobileOpen] = useState(false);
  const [busy, setBusy] = useState(false),
    [submissionError, setError] = useState(""),
    [bootError, setBootError] = useState("");
  useAnalysisProgress(
    notesDialog ? null : notes,
    (status, detail) => {
      setNotes(
        (current) =>
          current &&
          (detail
            ? attachNotes(detail, current, current)
            : { ...current, status }),
      );
    },
    setError,
  );
  function changeNotes(item: StudyNotes | null) {
    setError("");
    setNotes(item);
    if (item && item.id !== notes?.id) {
      requestAnimationFrame(() => {
        composerRef.current?.focus({ preventScroll: true });
        composerRef.current?.scrollIntoView({ block: "start" });
      });
    }
  }
  const [jobs, setJobs] = useState<VideoJob[]>([]),
    [selectedId, setSelected] = useState<string | null>(
      pending?.resume || null,
    );
  const [listRetry, setListRetry] = useState(0),
    [listLoading, setListLoading] = useState(true),
    [listError, setListError] = useState<string | null>(null);
  const [playback, setPlayback] = useState<SubmittedPlayback | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<VideoJob | null>(null),
    [deleteError, setDeleteError] = useState(""),
    [deleting, setDeleting] = useState(false);
  const cancelDeleteRef = useRef<HTMLButtonElement>(null),
    composerRef = useRef<HTMLFormElement>(null),
    topicRef = useRef<HTMLTextAreaElement>(null),
    navigation = useRef(0),
    lock = useRef(false),
    deleted = useRef(new Set<string>());
  const selected = jobs.find((j) => j.id === selectedId);
  const language = config.languages.find(
    (item) => item.code === draft.language,
  );
  const microphone = useDictation(draft.language, (text) => {
    setError("");
    setTopic(
      (current) =>
        current + (current && !/\s$/.test(current) ? " " : "") + text,
    );
    requestAnimationFrame(() => topicRef.current?.focus());
  });
  const polling = selected && active(selected);
  const closeMobile = useCallback(() => setMobileOpen(false), []);
  function openView(next: StudioView) {
    microphone.cancel();
    setJump(null);
    navigation.current++;
    setPlayback(null);
    setView(next);
    closeMobile();
  }
  function openJob(id: string) {
    openView("chat");
    setSelected(id);
  }
  function newChat() {
    openView("chat");
    setSelected(null);
    if (!pending) {
      setNotes(null);
      setDraft(defaults);
      setTopic("");
      setError("");
    }
  }
  function saveDefaults(p: Preferences) {
    const next = { ...p, model: p.model ?? defaults.model };
    setDefaults(next);
    if (pending) return;
    // A model or quality edit should not discard this lesson's quick picks.
    setDraft((prev) => ({
      ...next,
      seconds: defaults.seconds === next.seconds ? prev.seconds : next.seconds,
      ...(defaults.language === next.language && prev.language !== next.language
        ? { language: prev.language, voice: prev.voice }
        : {}),
    }));
  }
  function update(key: "topic", value: string): void;
  function update<K extends keyof Preferences>(
    key: K,
    value: Preferences[K],
  ): void;
  function update(
    key: keyof typeof request,
    value: (typeof request)[keyof typeof request],
  ) {
    if (microphone.active) return;
    if (microphone.error || microphone.review) microphone.cancel();
    setError("");
    if (key === "topic") setTopic(String(value));
    else if (key === "language" && value === defaults.language)
      setDraft((prev) => ({ ...prev, language: value, voice: defaults.voice }));
    else setDraft((prev) => changePreference(config, prev, key, value));
  }
  useEffect(() => {
    let stale = false,
      timer = 0,
      running = false;
    async function refresh() {
      if (stale || document.hidden || running) return;
      running = true;
      clearTimeout(timer);
      try {
        const rows = await library();
        if (stale || document.hidden) return;
        setJobs((prev) => {
          const merged = new Map(rows);
          for (const j of prev) {
            const listed = merged.get(j.id);
            // A selected active job is removed only by an authoritative detail 404.
            if (
              listed
                ? listed.revision <= j.revision
                : j.id === selectedId && active(j)
            )
              merged.set(j.id, j);
          }
          return [...merged.values()].filter((j) => !deleted.current.has(j.id));
        });
        setListError(null);
      } catch {
        if (!stale) setListError("Could not refresh your library.");
      } finally {
        running = false;
        if (!stale) {
          setListLoading(false);
          timer = window.setTimeout(refresh, 20000);
        }
      }
    }
    void refresh();
    document.addEventListener("visibilitychange", refresh);
    return () => {
      stale = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [listRetry, selectedId]);
  useEffect(() => {
    if (!polling || !selectedId || view !== "chat") return;
    let stale = false,
      timer = 0,
      running = false,
      delay = detailInterval,
      awaitingOpening = true;
    warmHls();
    async function detail() {
      if (document.hidden || stale || running) return;
      running = true;
      clearTimeout(timer);
      const started = performance.now();
      try {
        const job = await loadJob(selectedId!);
        if (stale) return;
        delay = detailInterval;
        setBootError("");
        if (job) {
          awaitingOpening = job.preview_ready_to_play !== true;
          setJobs((prev) => applyDetail(prev, job));
        }
      } catch (e) {
        if (stale) return;
        if (e instanceof ApiError && e.status === 404) {
          setJobs((rows) => rows.filter((j) => j.id !== selectedId));
          setSelected(null);
          setPlayback(null);
        } else {
          delay = Math.min(8000, delay * 2);
          setBootError("Connection interrupted. Retrying…");
        }
      } finally {
        running = false;
        if (!stale)
          timer = window.setTimeout(
            detail,
            nextDetailDelay(
              delay,
              performance.now() - started,
              awaitingOpening,
            ),
          );
      }
    }
    // The worker may have granted playback as the browser filled its first
    // two fragments. Recheck once now, preserving serial fetches and backoff.
    function onBuffered() {
      if (awaitingOpening && delay === detailInterval) void detail();
    }
    void detail();
    playback?.video.addEventListener(openingBufferEvent, onBuffered);
    document.addEventListener("visibilitychange", detail);
    return () => {
      stale = true;
      clearTimeout(timer);
      playback?.video.removeEventListener(openingBufferEvent, onBuffered);
      document.removeEventListener("visibilitychange", detail);
    };
  }, [selectedId, polling, view, playback]);
  function requestDelete(job: VideoJob) {
    microphone.cancel();
    closeMobile();
    setDeleteTarget(job);
    setDeleteError("");
  }
  useEffect(() => {
    if (!deleteTarget) return;
    const prior = document.activeElement;
    cancelDeleteRef.current?.focus();
    function key(e: KeyboardEvent) {
      if (e.key === "Escape" && !deleting) setDeleteTarget(null);
      if (e.key === "Tab") {
        e.preventDefault();
        const b = cancelDeleteRef.current;
        (document.activeElement === b
          ? (b?.nextElementSibling as HTMLElement)
          : b
        )?.focus();
      }
    }
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("keydown", key);
      if (prior instanceof HTMLElement) prior.focus();
    };
  }, [deleteTarget, deleting]);
  async function confirmDelete() {
    if (!deleteTarget || deleting) return;
    setDeleting(true);
    try {
      await api("jobs/" + deleteTarget.id, "DELETE");
      deleted.current.add(deleteTarget.id);
      setJobs((prev) => prev.filter((j) => j.id !== deleteTarget.id));
      if (deleteTarget.id === selectedId) newChat();
      setDeleteTarget(null);
    } catch {
      setDeleteError("Deletion failed. Please try again.");
    } finally {
      setDeleting(false);
    }
  }
  const lengths = config.durations;
  const { study, issue: studyIssue } = notes ? prepareStudy(notes) : {};
  const normalized =
    topic.trim().normalize("NFC") || (notes ? defaultQuestion : "");
  const size = [...normalized].length;
  const invalid =
    size === 0 ||
    size > 2000 ||
    /[\p{Cc}\p{Cs}]/u.test(normalized.replace(/[\t\n\r]/g, ""));
  const disabled = !config.generation_enabled;
  const optionError = unavailable(config, draft);
  const issue =
    optionError ||
    (invalid
      ? "Enter a topic of up to 2,000 characters without special controls."
      : "");
  const formError =
    microphone.error ||
    submissionError ||
    listError ||
    (!microphone.active && !pending && !disabled && (topic || optionError)
      ? issue
      : "");
  const booting = listLoading && !jobs.length;
  function generate(event: FormEvent) {
    event.preventDefault();
    if (canSend) void send();
  }
  async function resume(job: VideoJob) {
    if (microphone.active)
      throw new Error("Finish or cancel voice input first.");
    if (pending && pending.resume !== job.id)
      throw new Error("Check your pending submission first.");
    await send(job.id);
  }
  async function send(resumeId?: string) {
    if (lock.current) return;
    const { revision: _revision, ...prefs } = draft;
    const p = pending ?? {
      resume: resumeId,
      key: crypto.randomUUID(),
      body: {
        ...prefs,
        model,
        topic: normalized,
        ...(!resumeId && study ? { study } : {}),
      },
    };
    const intent = preparePlayback(p.key);
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(p));
    } catch {
      setError("Enable session storage to submit safely.");
      return;
    }
    lock.current = true;
    setBusy(true);
    setError("");
    setPending(p);
    setPlayback(null);
    if (!p.resume) setSelected(null);
    const ticket = ++navigation.current;
    performance.mark(p.resume ? "chalk-resume" : "chalk-generate");
    try {
      const accepted = await submit(p.body, p.key, p.resume);
      const job = await loadJob(accepted.id);
      performance.mark("chalk-accepted");
      sessionStorage.removeItem(storageKey);
      setPending(null);
      if (deleted.current.has(job.id)) return;
      setJobs((prev) => [job, ...prev.filter((j) => j.id !== job.id)]);
      setListRetry((v) => v + 1);
      if (!p.resume) {
        setTopic("");
        setNotes(null);
      }
      if (ticket === navigation.current) {
        setSelected(job.id);
        setPlayback(intent);
      }
    } catch (e) {
      if (e instanceof ApiError && e.status < 500 && e.status !== 401) {
        setPending(null);
        sessionStorage.removeItem(storageKey);
      }
      setError(
        e instanceof ApiError
          ? e.message
          : "Connection lost. Check submission to recover safely.",
      );
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  const topicLocked = busy || Boolean(pending) || microphone.active;
  const fieldsLocked = topicLocked;
  const sharesNotesWithCerebras =
    notes &&
    !disabled &&
    config.models.some((m) => m.id === model && m.provider === "cerebras");
  const canSend =
    !busy &&
    !microphone.active &&
    Boolean(pending || ((!notes || study) && !disabled && !issue));
  const composer = (
    <form
      ref={composerRef}
      aria-label="Lesson composer"
      tabIndex={-1}
      onSubmit={generate}
      aria-busy={busy}
      className="@container relative scroll-mt-3 rounded-3xl border border-border bg-card p-2.5 shadow-lg shadow-black/[0.03]"
    >
      {!notes && selected?.study && (
        <ContinueNotes
          key={selected.id}
          study={selected.study}
          jobs={jobs}
          onChange={changeNotes}
          disabled={fieldsLocked}
        />
      )}
      {notes && (
        <>
          <Attachment
            item={notes}
            disabled={fieldsLocked}
            onOpen={() => setNotesDialog({ initial: notes })}
            onChange={changeNotes}
          />
          <StudyOptions
            item={notes}
            jobs={jobs}
            current={selected?.id}
            onOpen={openJob}
            locked={fieldsLocked}
            issue={studyIssue}
            onChange={changeNotes}
            onReview={() => setNotesDialog({ initial: notes, review: true })}
          />
        </>
      )}
      {microphone.review && !pending && request.topic && (
        <p role="status" className="px-3 pt-1 text-xs text-muted-foreground">
          Check the transcript and edit any mistakes before generating.
        </p>
      )}
      <textarea
        id="az-topic"
        ref={topicRef}
        value={request.topic}
        disabled={topicLocked}
        onChange={(e) => update("topic", e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (canSend) e.currentTarget.form?.requestSubmit();
          }
        }}
        placeholder={
          notes
            ? "Add a question or leave blank for the main ideas…"
            : selected
              ? "Start a new explanation…"
              : "Ask Chalk AI to explain anything…"
        }
        aria-label="Lesson question"
        aria-describedby="az-form-error"
        rows={2}
        className="flex min-h-16 w-full resize-none rounded-md bg-transparent px-3 pt-2 pb-2 text-[15px] outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-50"
      />
      <div className="wb-composer-tools mt-1 mb-1 grid items-center gap-1.5 px-1">
        <AttachButton
          disabled={fieldsLocked}
          onOpen={() => setNotesDialog({ initial: null })}
        />
        <SelectMenu
          label="Lesson language"
          pill={{
            icon: Languages,
            width: 248,
            title: "Language for voice input, narration and diagrams",
          }}
          value={request.language}
          options={config.languages.map(({ code, name, native_name }) => ({
            value: code,
            label: name,
            description: name === native_name ? undefined : native_name,
            lang: code,
          }))}
          onChange={(code) => update("language", code)}
          disabled={fieldsLocked}
        />
        <SelectMenu
          label="Target length"
          pill={{ icon: Clock3, width: 154, title: "Target video length" }}
          value={String(request.seconds)}
          options={lengths.map((n) => ({
            value: String(n),
            label: lengthLabel(n),
          }))}
          onChange={(seconds) => update("seconds", Number(seconds))}
          disabled={fieldsLocked}
        />

        <div
          className={
            microphone.active
              ? "col-span-full w-full"
              : "ml-auto flex items-center gap-1.5"
          }
        >
          <Dictation
            input={microphone}
            language={language?.name ?? draft.language}
            disabled={disabled || topicLocked || !language}
          />
          {!microphone.active && (
            <button
              type="submit"
              disabled={!canSend}
              aria-label={pending ? "Check submission" : "Generate video"}
              aria-describedby={
                sharesNotesWithCerebras ? "notes-recipient" : undefined
              }
              className={
                "ml-auto flex size-11 shrink-0 items-center justify-center rounded-full transition-colors " +
                (canSend
                  ? "bg-primary text-primary-foreground hover:bg-primary/90"
                  : "bg-secondary text-muted-foreground")
              }
            >
              {busy ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <ArrowUp className="size-4" />
              )}
            </button>
          )}
        </div>
      </div>

      {sharesNotesWithCerebras && (
        <p
          id="notes-recipient"
          role="status"
          className="px-3 pt-1 text-xs text-muted-foreground"
        >
          Generating this lesson sends selected PDF excerpts to Cerebras.
        </p>
      )}
      {disabled && !pending && (
        <p role="status" className="px-3 pt-1 text-xs text-muted-foreground">
          Generation is off. You can still play saved lessons.
        </p>
      )}
      {pending && !busy && (
        <p className="px-3 pb-2 text-xs text-amber-700" role="status">
          A previous submission is awaiting confirmation. Check submission to
          safely reuse the same request.
        </p>
      )}

      <div
        id="az-form-error"
        className={formError ? "px-3 pb-2 text-sm text-destructive" : undefined}
        role={formError ? "alert" : undefined}
      >
        {formError}
      </div>
    </form>
  );
  return (
    <div className="flex h-dvh w-full overflow-hidden bg-background text-foreground">
      <a
        href="#studio-main"
        className="sr-only fixed left-3 top-3 z-[70] rounded-lg bg-primary px-4 py-3 text-sm font-medium text-primary-foreground focus:not-sr-only"
      >
        Skip to studio
      </a>
      <Sidebar
        jobs={booting || (listLoading && !jobs.length) ? undefined : jobs}
        activeJobId={selectedId}
        view={view}
        collapsed={collapsed}
        mobileOpen={mobileOpen}
        onCloseMobile={closeMobile}
        onToggleCollapse={() => setCollapsed((value) => !value)}
        onNewChat={newChat}
        onSelectChat={openJob}
        onDeleteChat={requestDelete}
        onOpenPaths={() => openView("paths")}
        onOpenProgress={() => openView("progress")}
        onOpenGallery={() => openView("gallery")}
        onOpenSettings={() => openView("settings")}
        userLabel={user.display_name}
        onLogout={() => {
          microphone.cancel();
          onLogout();
        }}
      />
      <main
        id="studio-main"
        tabIndex={-1}
        className="flex min-w-0 flex-1 flex-col overflow-hidden outline-none"
      >
        <header className="flex min-h-14 shrink-0 items-center gap-3 border-b border-border bg-background/95 px-3 backdrop-blur md:hidden">
          <button
            type="button"
            onClick={(event) => {
              event.currentTarget.focus();
              setCollapsed(false);
              microphone.cancel();
              setMobileOpen(true);
            }}
            aria-label="Open navigation"
            aria-controls="studio-sidebar"
            aria-expanded={mobileOpen}
            className="flex size-11 items-center justify-center rounded-xl text-foreground transition-colors hover:bg-accent"
          >
            <Menu className="size-5" />
          </button>
          <BrandMark size={26} />
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-foreground">
              {viewLabels[view][0]}
            </p>
            <p className="truncate text-xs text-muted-foreground">
              {viewLabels[view][1]}
            </p>
          </div>
        </header>
        {bootError && (
          <div
            role="alert"
            className="m-3 shrink-0 rounded-xl border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive"
          >
            <p>{bootError}</p>
            <button
              type="button"
              onClick={() => location.reload()}
              className="mt-1 min-h-8 underline"
            >
              Try again
            </button>
          </div>
        )}

        {view === "chat" && pending && !pending.resume && (
          <div className="mx-auto max-w-2xl w-full p-4">
            <p className="ml-auto max-w-[85%] truncate rounded-2xl bg-primary text-primary-foreground px-4 py-2">
              {pending.body.topic}
            </p>
            <p role="status">
              {busy ? "Submitting your video…" : "Confirmation pending"}
            </p>
          </div>
        )}
        <StudyMemory
          jump={jump}
          open={() => openView("progress")}
          className={
            "min-h-0 flex-1" +
            (view === "settings" || view === "paths" || view === "progress"
              ? " overflow-y-auto scrollbar-thin"
              : "")
          }
        >
          {view === "progress" ? (
            <Progress
              voiceLanguage={config.generation_enabled ? language : undefined}
              jobs={jobs}
              tutorEnabled={config.tutor_enabled}
              draftLesson={
                config.generation_enabled && !pending
                  ? (prompt, language) => {
                      if (
                        (topic.trim() || notes) &&
                        !confirm(
                          "Replace the unsent lesson draft with this suggestion?",
                        )
                      )
                        return;
                      newChat();
                      setDraft(
                        changePreference(
                          config,
                          defaults,
                          "language",
                          language,
                        ),
                      );
                      setTopic(prompt);
                      requestAnimationFrame(() => topicRef.current?.focus());
                    }
                  : undefined
              }
              openLesson={(job, atMs, mode) => {
                openJob(job);
                setJump({ job, atMs, mode });
              }}
              openPath={(id) => {
                setPathVisit(id ? { id } : undefined);
                openView("paths");
              }}
            />
          ) : view === "paths" ? (
            <Paths
              defaults={defaults}
              model={model}
              config={config}
              locked={busy || !!pending}
              selected={pathVisit?.id ?? null}
              initialChapter={pathVisit?.chapter}
              select={(id, chapter) =>
                setPathVisit(id ? { id, chapter } : undefined)
              }
              open={(job, intent, chapter) => {
                if (pathVisit)
                  setPathVisit({ id: pathVisit.id, job: job.id, chapter });
                setJobs((prev) => [
                  job,
                  ...prev.filter((j) => j.id !== job.id),
                ]);
                openJob(job.id);
                setPlayback(intent);
              }}
            />
          ) : view === "settings" ? (
            <SettingsPage
              modelLocked={busy || Boolean(pending) || disabled}
              config={config}
              settings={defaults}
              onSaved={saveDefaults}
              onClose={() => openView("chat")}
            />
          ) : view === "gallery" ? (
            <GalleryView
              jobs={jobs}
              onOpen={openJob}
              onDelete={requestDelete}
              loading={listLoading}
              error={listError}
              onRefresh={() => {
                setListLoading(true);
                setListRetry((value) => value + 1);
              }}
            />
          ) : (
            <ChatView
              backToPath={
                pathVisit?.job && pathVisit.job === selectedId
                  ? () => openView("paths")
                  : undefined
              }
              tutorEnabled={config.tutor_enabled}
              onEnterTutor={microphone.cancel}
              job={selected}
              playback={playback}
              composer={composer}
              hasNotes={Boolean(notes)}
              onExample={(topic) => {
                update("topic", topic);
                topicRef.current?.focus();
              }}
              onResume={resume}
              onDelete={requestDelete}
              locked={fieldsLocked}
            />
          )}
        </StudyMemory>
      </main>
      {notesDialog && (
        <NotesDialog
          initial={notesDialog.initial}
          review={notesDialog.review}
          enabled={!disabled}
          attached={notes}
          onChange={changeNotes}
          onClose={() => setNotesDialog(null)}
        />
      )}
      {deleteTarget && (
        <div
          className="fixed inset-0 z-[80] flex items-center justify-center bg-foreground/35 p-4 backdrop-blur-[1px]"
          onClick={(e) => {
            if (e.target === e.currentTarget && !deleting)
              setDeleteTarget(null);
          }}
        >
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="delete-dialog-title"
            aria-describedby="delete-dialog-desc"
            className="w-full max-w-md rounded-2xl border border-border bg-card p-5 shadow-xl"
          >
            <div className="flex items-start gap-3">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-destructive/10 text-destructive">
                <Trash2 className="size-5" aria-hidden="true" />
              </span>
              <div className="min-w-0 flex-1">
                <h2
                  id="delete-dialog-title"
                  className="text-base font-semibold text-foreground"
                >
                  Delete video and chat?
                </h2>
                <p
                  className="mt-1 truncate text-sm font-medium text-foreground/85"
                  title={deleteTarget.title || deleteTarget.topic}
                >
                  “{deleteTarget.title || deleteTarget.topic}”
                </p>
                <p
                  id="delete-dialog-desc"
                  className="mt-1.5 text-sm text-muted-foreground"
                >
                  {active(deleteTarget)
                    ? "This stops new work and removes the chat and its stored video. Requests already sent may still be billed."
                    : "This removes the chat and video from your library and deletes the stored media. This cannot be undone."}
                </p>
              </div>
            </div>
            {deleteError && (
              <p
                role="alert"
                className="mt-3 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive"
              >
                {deleteError}
              </p>
            )}
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                ref={cancelDeleteRef}
                disabled={deleting}
                onClick={() => setDeleteTarget(null)}
                className="inline-flex min-h-11 items-center justify-center rounded-lg border border-border bg-card px-4 text-sm font-medium text-foreground transition-colors hover:bg-accent disabled:opacity-50"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deleting}
                onClick={() => {
                  void confirmDelete();
                }}
                className="inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-destructive px-4 text-sm font-medium text-destructive-foreground transition-colors hover:bg-destructive/90 disabled:opacity-50"
              >
                {deleting && (
                  <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                )}
                {deleting ? "Deleting…" : "Delete"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
