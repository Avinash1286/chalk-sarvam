import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from "react";
import { Practice } from "./Practice";
import { ListChecks, FileText, X } from "lucide-react";
import { ApiError, request, type VideoJob } from "./api";
import { clock } from "./live/moment";
import { PdfPage, PdfZoom } from "./PdfPage";
import {
  currentScene,
  published,
  type SourceMap,
  type SourceScene,
} from "./sources";

type Props = {
  videoRef: RefObject<HTMLVideoElement | null>;
  job: VideoJob;
  locked: boolean;
  onSeek: (seconds: number) => void;
};

export function StudyGuide(props: Props & { onPractice: () => void }) {
  const [panel, setPanel] = useState<"sources" | "practice" | null>(null);
  const [practiced, setPracticed] = useState(false);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="moment-launch aria-expanded:border-amber-400 aria-expanded:bg-amber-50"
          aria-expanded={panel === "sources"}
          onClick={() => setPanel(panel === "sources" ? null : "sources")}
        >
          <FileText size={16} aria-hidden /> Sources
        </button>
        {props.job.status === "ready" && (
          <button
            type="button"
            className="moment-launch aria-expanded:border-amber-400 aria-expanded:bg-amber-50"
            aria-expanded={panel === "practice"}
            onClick={() => {
              if (panel === "practice") {
                setPanel(null);
                return;
              }
              props.onPractice();
              setPracticed(true);
              setPanel("practice");
            }}
          >
            <ListChecks size={16} aria-hidden /> Practice
          </button>
        )}
      </div>
      {panel === "sources" && <Sources {...props} />}
      {practiced && <Practice {...props} visible={panel === "practice"} />}
    </div>
  );
}

function Sources({ videoRef, job, onSeek, locked }: Props) {
  const [data, setData] = useState<SourceMap>();
  const [failure, setFailure] = useState<"missing" | "offline" | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [active, setActive] = useState<number>();
  const [loaded, setLoaded] = useState(false);
  const [pinned, setPinned] = useState<number>();
  const [selection, setSelection] = useState<{
    scene: number;
    citation: number;
  }>();
  const source = job.study!.document;
  const [zoomed, setZoomed] = useState(false);
  const section = useRef<HTMLElement>(null);
  const pin = useRef<HTMLDivElement>(null);
  const pageLink = useRef<HTMLButtonElement>(null);
  const ready = Boolean(data && active !== undefined);
  useLayoutEffect(() => {
    if (ready) section.current?.scrollIntoView({ block: "nearest" });
  }, [ready]);

  useEffect(() => {
    let closed = false;
    function removed(event: Event) {
      if ((event as CustomEvent<string>).detail === source) {
        closed = true;
        setData(undefined);
        setFailure("missing");
      }
    }
    window.addEventListener("chalk-document-removed", removed);
    setFailure(null);
    void request<SourceMap>("jobs/" + encodeURIComponent(job.id) + "/sources")
      .then((result) => {
        if (closed) return;
        if (result.document !== source) throw Error();
        setData(result);
      })
      .catch((error) => {
        if (closed) return;
        setData(undefined);
        setFailure(
          error instanceof ApiError && [404, 410].includes(error.status)
            ? "missing"
            : "offline",
        );
      });
    return () => {
      closed = true;
      window.removeEventListener("chalk-document-removed", removed);
    };
  }, [source, job.id, job.preview_scene_count, job.status, attempt]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || !data) return;
    const listeners = new AbortController();
    const sync = () => {
      setLoaded(video.readyState >= video.HAVE_METADATA);
      setActive(
        currentScene(data.scenes, video.currentTime, video.ended)?.number,
      );
    };
    for (const event of [
      "loadedmetadata",
      "emptied",
      "timeupdate",
      "seeked",
      "seeking",
      "ended",
    ]) {
      video.addEventListener(event, sync, { signal: listeners.signal });
    }
    sync();
    return () => listeners.abort();
  }, [data, videoRef]);

  if (failure === "missing")
    return (
      <p role="status" className="text-sm">
        The original notes are no longer available. You can still watch this
        lesson.
      </p>
    );
  if (failure)
    return (
      <p role="alert" className="text-sm">
        Couldn’t load sources.{" "}
        <button
          type="button"
          className="underline"
          onClick={() => setAttempt((n) => n + 1)}
        >
          Retry sources
        </button>
      </p>
    );
  if (!data)
    return (
      <p role="status" className="text-sm">
        Finding the supporting pages…
      </p>
    );

  const scenes = data.scenes;
  const shown = scenes.find((scene) => scene.number === (pinned ?? active));
  const citations = shown?.concepts.flatMap((c) => c.evidence) ?? [];
  const entry = selection?.scene === shown?.number ? selection?.citation : 0;
  const current = selection && citations[entry ?? 0];
  function seek(scene: SourceScene) {
    if (locked || !loaded || !published(scene, job.published_seconds)) return;
    if (pinned !== undefined) setPinned(scene.number);
    onSeek(scene.startMs / 1000);
  }
  function closePage() {
    pageLink.current?.focus();
    setSelection(undefined);
    setZoomed(false);
  }

  return (
    <section
      ref={section}
      aria-label="Lesson sources"
      className="scroll-my-3 space-y-3 rounded-2xl border bg-card p-3 text-sm wrap-anywhere sm:p-4"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3
          className="min-w-0 flex-1 truncate font-semibold"
          title={data.title}
        >
          {data.title}
        </h3>
        <label className="flex min-h-8 items-center gap-1.5 text-xs">
          <input
            type="checkbox"
            className="size-4 accent-primary"
            disabled={!shown}
            checked={pinned === undefined}
            onChange={(e) =>
              setPinned(e.target.checked ? undefined : shown?.number)
            }
          />
          Follow playback
        </label>
      </div>
      <div
        className="flex flex-wrap gap-1.5"
        role="group"
        aria-label="Scene timestamps"
      >
        {scenes.map((scene) => (
          <button
            type="button"
            key={scene.number}
            aria-label={
              "Seek to scene " +
              scene.number +
              " at " +
              clock(scene.startMs / 1000)
            }
            aria-current={active === scene.number ? "time" : undefined}
            disabled={
              locked || !loaded || !published(scene, job.published_seconds)
            }
            className={
              "min-h-9 rounded-lg border px-2 text-xs font-medium tabular-nums disabled:opacity-50 " +
              (active === scene.number
                ? "bg-primary text-primary-foreground"
                : "hover:bg-accent")
            }
            onClick={() => seek(scene)}
          >
            {clock(scene.startMs / 1000)}
          </button>
        ))}
      </div>
      {!shown || !citations.length ? (
        <p className="text-muted-foreground">No citation for this moment.</p>
      ) : (
        <>
          <div className="max-h-64 space-y-3 overflow-auto" key={shown.number}>
            {shown.concepts.map((concept) => (
              <article key={concept.id} className="space-y-1">
                <h4
                  dir="auto"
                  className={
                    "border-l-4 pl-2 font-medium " +
                    (active === shown.number
                      ? "border-amber-400"
                      : "border-border")
                  }
                >
                  {concept.title}
                </h4>
                {concept.evidence.map((citation, i) => (
                  <div
                    key={i}
                    className="flex flex-wrap items-baseline gap-1.5 rounded-lg bg-muted/60 p-2.5"
                  >
                    <button
                      ref={current === citation ? pageLink : undefined}
                      type="button"
                      aria-pressed={current === citation}
                      className="inline-flex min-h-9 items-center gap-1 rounded-lg border bg-card px-2 text-xs font-medium hover:bg-accent aria-pressed:border-amber-400"
                      onClick={() => {
                        setSelection({
                          scene: shown.number,
                          citation: citations.indexOf(citation),
                        });
                        requestAnimationFrame(() => {
                          pin.current?.focus({ preventScroll: true });
                          pin.current?.scrollIntoView({ block: "start" });
                        });
                      }}
                    >
                      <FileText size={14} aria-hidden />
                      Page {citation.page}
                    </button>
                    <blockquote
                      dir="auto"
                      className="min-w-[min(100%,12rem)] flex-1 text-sm leading-relaxed"
                    >
                      {current === citation ? (
                        <mark className="bg-amber-100 text-foreground">
                          {citation.quote}
                        </mark>
                      ) : (
                        citation.quote
                      )}
                    </blockquote>
                  </div>
                ))}
              </article>
            ))}
          </div>
          {current && (
            <div
              ref={pin}
              tabIndex={-1}
              role="region"
              aria-label="Original document page"
              onKeyDown={(e) => {
                if (e.key === "Escape") closePage();
              }}
              className="scroll-mt-3 overflow-hidden rounded-xl border bg-muted"
            >
              <div className="flex items-center gap-1 border-b bg-card px-2 py-1 text-xs">
                <span className="mr-auto pl-1">
                  Original PDF · Page {current.page}
                </span>
                <PdfZoom zoomed={zoomed} onChange={setZoomed} />
                <button
                  type="button"
                  aria-label="Close source page"
                  className="grid size-10 shrink-0 place-items-center rounded-lg hover:bg-muted"
                  onClick={closePage}
                >
                  <X size={16} />
                </button>
              </div>
              <div tabIndex={0} className="max-h-[60dvh] overflow-auto p-2">
                <PdfPage
                  id={source}
                  number={current.page}
                  citation={current}
                  zoomed={zoomed}
                />
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
