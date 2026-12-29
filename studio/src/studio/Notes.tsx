import { attachNotes, type StudyNotes } from "./study";
import {
  useEffectEvent,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  FileText,
  Paperclip,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { ApiError, request, uploadNotes } from "./api";
import { PdfPage, PdfZoom } from "./PdfPage";
import {
  NoteConcepts,
  type DocumentText,
  type AnalysisStatus,
} from "./NoteConcepts";

export type Notes = {
  id: string;
  title: string;
  pages: number;
  createdAt: number;
};

const action =
  "inline-flex min-h-10 items-center justify-center gap-1.5 rounded-xl border bg-card px-3 text-sm font-medium hover:bg-accent disabled:opacity-40";
const primary =
  "inline-flex min-h-10 items-center justify-center gap-2 rounded-xl bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50";
const count = (item: Notes) =>
  item.pages + (item.pages === 1 ? " page" : " pages");
const path = (item: Notes) => "documents/" + encodeURIComponent(item.id);

function PageNavigation({
  page,
  total,
  onPage,
}: {
  page: number;
  total: number;
  onPage: (page: number) => void;
}) {
  const [draft, setDraft] = useState<string>();
  return (
    <div className="inline-flex items-center gap-1.5">
      <button
        type="button"
        aria-label="Previous page"
        disabled={page === 1}
        className={action}
        onClick={() => onPage(page - 1)}
      >
        <ChevronLeft size={16} />
      </button>
      <label className="inline-flex items-center gap-1.5 text-sm tabular-nums">
        Page
        <input
          type="number"
          min={1}
          max={total}
          required
          inputMode="numeric"
          enterKeyHint="go"
          aria-label="Go to page"
          className="min-h-10 w-12 rounded-lg border bg-card text-center [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none"
          value={draft ?? page}
          onFocus={(e) => e.currentTarget.select()}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={(e) => {
            if (draft === undefined) return;
            if (e.currentTarget.validity.valid)
              onPage(e.currentTarget.valueAsNumber);
            setDraft(undefined);
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape" && draft !== undefined) {
              e.preventDefault();
              setDraft(undefined);
            } else if (e.key === "Enter") {
              e.preventDefault();
              if (e.currentTarget.reportValidity()) e.currentTarget.blur();
            }
          }}
        />
        of {total}
      </label>
      <span className="sr-only" aria-live="polite">
        Page {page} of {total}
      </span>
      <button
        type="button"
        aria-label="Next page"
        disabled={page === total}
        className={action}
        onClick={() => onPage(page + 1)}
      >
        <ChevronRight size={16} />
      </button>
    </div>
  );
}

export function Attachment({
  item,
  disabled,
  onChange,
  onOpen,
}: {
  item: Notes;
  disabled: boolean;
  onChange: (item: null) => void;
  onOpen: () => void;
}) {
  return (
    <div className="mx-1 mb-1 flex max-w-full items-center gap-1 rounded-xl border bg-muted/60">
      <button
        type="button"
        aria-label="Preview notes"
        disabled={disabled}
        onClick={onOpen}
        className="flex min-w-0 flex-1 items-center gap-2 rounded-xl p-2.5 text-left hover:bg-muted"
      >
        <FileText className="size-5 shrink-0" />
        <span className="truncate text-sm font-medium">{item.title}</span>
        <span className="shrink-0 text-xs text-muted-foreground">
          {item.pages > 0 && count(item)}
        </span>
      </button>
      <button
        type="button"
        className="grid size-10 shrink-0 place-items-center rounded-xl hover:bg-accent"
        aria-label="Detach notes"
        disabled={disabled}
        onClick={() => onChange(null)}
      >
        <X size={16} />
      </button>
    </div>
  );
}

export function AttachButton({
  disabled,
  onOpen,
}: {
  disabled: boolean;
  onOpen: () => void;
}) {
  return (
    <button
      type="button"
      aria-label="Attach PDF"
      title="Upload a PDF or open saved notes"
      className="wb-pill gap-1.5"
      disabled={disabled}
      onClick={onOpen}
    >
      <Paperclip size={15} />
      <span>PDF</span>
    </button>
  );
}

export function useAnalysisProgress(
  item: { id: string; status: AnalysisStatus } | undefined | null,
  updateStatus: (status: AnalysisStatus, detail?: DocumentText) => void,
  onFailure: (message: string) => void,
) {
  const id = item?.id,
    status = item?.status;
  const changed = useEffectEvent(updateStatus);
  const report = useEffectEvent(onFailure);
  useEffect(() => {
    if (!id || (status !== "running" && status !== "queued")) return;
    const base = "documents/" + encodeURIComponent(id);
    let closed = false,
      timer = 0;
    async function check() {
      if (closed) return;
      if (document.hidden) {
        timer = window.setTimeout(check, 2500);
        return;
      }
      try {
        const update = await request<{ status: AnalysisStatus }>(
          base + "/status",
        );
        if (closed) return;
        if (update.status === "ready") {
          const result = await request<DocumentText>(base);
          if (!closed) changed(result.status, result);
        } else if (update.status !== status) {
          changed(update.status);
        } else {
          timer = window.setTimeout(check, 1800);
        }
      } catch {
        if (!closed)
          report("Couldn’t check analysis. Refresh to check your saved work.");
      }
    }
    timer = window.setTimeout(check, 1200);
    return () => {
      closed = true;
      window.clearTimeout(timer);
    };
  }, [status, id]);
}

export function NotesDialog({
  review,
  initial,
  enabled,
  attached,
  onChange,
  onClose,
}: {
  initial: Notes | null;
  enabled: boolean;
  review?: boolean;
  attached: StudyNotes | null;
  onChange: (item: StudyNotes | null) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const [items, setItems] = useState<Notes[]>();
  const [selected, setSelected] = useState(initial);
  const [detail, setDetail] = useState<DocumentText>();
  const [index, setIndex] = useState(0);
  const [panel, setPanel] = useState<"pdf" | "text" | "concepts">("pdf");
  const [previewed, setPreviewed] = useState(false);
  const [zoomed, setZoomed] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const conceptTop = useRef(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);
  useEffect(() => {
    let stale = false;
    setDetail(undefined);
    setItems(undefined);
    const reviewing = review && selected === initial;
    setPanel(reviewing ? "concepts" : "pdf");
    setPreviewed(!reviewing);
    setZoomed(false);
    conceptTop.current = 0;
    setIndex(0);
    setConfirm(false);
    setError("");
    const load = selected
      ? request<DocumentText>(path(selected)).then((data) => {
          if (!stale) setDetail(data);
        })
      : request<Notes[]>("documents").then((data) => {
          if (!stale) setItems(data);
        });
    void load.catch(() => {
      if (!stale) setError("Couldn’t open your notes. Try again.");
    });
    return () => {
      stale = true;
    };
  }, [selected, retry, review, initial]);
  useLayoutEffect(() => {
    scroll.current?.scrollTo(0, panel === "concepts" ? conceptTop.current : 0);
  }, [index, panel]);
  function showPanel(next: typeof panel) {
    if (panel === "concepts")
      conceptTop.current = scroll.current?.scrollTop ?? 0;
    if (next === "pdf") setPreviewed(true);
    setPanel(next);
    scroll.current?.focus({ preventScroll: true });
  }
  function resizePreview(enlarge: boolean) {
    // Measure before changing width, while the old scroll range still exists.
    const viewport = scroll.current!;
    const position = viewport.scrollTop / viewport.scrollHeight;
    setZoomed(enlarge);
    requestAnimationFrame(() => {
      viewport.scrollTop = position * viewport.scrollHeight;
    });
  }

  useAnalysisProgress(
    detail,
    (status, updated) =>
      setDetail((current) => updated ?? (current && { ...current, status })),
    setError,
  );

  useEffect(() => {
    if (
      detail &&
      selected &&
      detail.id === selected.id &&
      attached?.id === selected.id &&
      (attached.status !== detail.status || !attached.pages)
    ) {
      onChange(attachNotes(detail, selected, attached));
    }
  }, [attached, selected, detail, onChange]);

  async function analyze(item: Notes, language: string) {
    if (!enabled || busy || error || confirm || detail?.status !== "idle")
      return;
    setBusy("Requesting analysis…");
    try {
      const base = path(item);
      const result = await request<{ status: AnalysisStatus }>(
        base + "/analyze",
        "POST",
        { language },
      );
      if (result.status === "ready")
        setDetail(await request<DocumentText>(base));
      else setDetail({ ...detail, status: result.status });
    } catch (e) {
      setError(
        e instanceof ApiError
          ? e.message
          : "Analysis request unconfirmed. Refresh to check its status.",
      );
    } finally {
      setBusy("");
    }
  }

  async function upload(file: File) {
    setBusy("Saving and reading your PDF…");
    setError("");
    try {
      setSelected(await uploadNotes(file));
    } catch (e) {
      setError(
        e instanceof ApiError
          ? e.message
          : "Check your saved notes before uploading again.",
      );
    } finally {
      setBusy("");
    }
  }
  async function remove(item: Notes) {
    setBusy("Deleting PDF…");
    setError("");
    try {
      await request(path(item), "DELETE");
      window.dispatchEvent(
        new CustomEvent("chalk-document-removed", { detail: item.id }),
      );
      if (attached?.id === item.id) onChange(null);
      setSelected(null);
    } catch {
      setError("Couldn’t delete your PDF. Please try again.");
    } finally {
      setBusy("");
    }
  }
  const page = detail?.pages[index];
  return (
    <dialog
      ref={dialog}
      aria-labelledby="notes-heading"
      onCancel={(e) => {
        e.preventDefault();
        if (busy) return;
        if (confirm) setConfirm(false);
        else onClose();
      }}
      className="m-auto max-h-none w-[min(52rem,96vw)] max-w-none rounded-2xl border bg-card text-foreground shadow-xl backdrop:bg-foreground/40"
    >
      <div className="flex max-h-[92dvh] flex-col">
        <header className="flex shrink-0 items-center gap-2 border-b p-3">
          {selected ? (
            <button
              type="button"
              aria-label="Back to my notes"
              className={action}
              disabled={!!busy}
              onClick={() => setSelected(null)}
            >
              <ArrowLeft size={16} />
            </button>
          ) : (
            <FileText size={20} className="ml-2" />
          )}
          <h2
            id="notes-heading"
            className="min-w-0 flex-1 truncate font-semibold"
          >
            {selected?.title ?? "My notes"}
          </h2>
          <button
            type="button"
            aria-label="Close notes"
            className={action}
            onClick={onClose}
            disabled={!!busy}
          >
            <X size={16} />
          </button>
        </header>
        {error && (
          <div
            role="alert"
            className="flex items-center justify-between gap-2 p-3 text-sm text-destructive"
          >
            {error}
            <button
              type="button"
              className={action}
              onClick={() => setRetry((n) => n + 1)}
            >
              Refresh
            </button>
          </div>
        )}
        {busy && (
          <p role="status" className="p-3 text-sm">
            {busy}
          </p>
        )}
        {!selected ? (
          <div className="min-h-0 overflow-auto p-4">
            <input
              ref={input}
              type="file"
              accept=".pdf,application/pdf"
              hidden
              aria-label="Upload PDF"
              onChange={(e) => {
                const file = e.currentTarget.files?.[0];
                e.currentTarget.value = "";
                if (file) void upload(file);
              }}
            />
            <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed bg-muted/40 p-6">
              <button
                type="button"
                disabled={!!busy}
                onClick={() => input.current?.click()}
                className={primary}
              >
                <Upload size={16} />
                Upload PDF
              </button>
              <p className="text-center text-xs text-muted-foreground">
                Save a private copy and preview the text in each page.
              </p>
            </div>
            {items?.length ? (
              <ul className="mt-3 divide-y">
                {items.map((item) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      disabled={!!busy}
                      className="flex w-full items-center gap-2 rounded-lg p-3 text-left text-sm hover:bg-accent"
                      onClick={() => setSelected(item)}
                    >
                      <FileText size={18} className="shrink-0" />
                      <span className="flex-1 truncate">{item.title}</span>
                      <span className="shrink-0 text-xs text-muted-foreground">
                        {count(item)}
                      </span>
                      <ChevronRight size={16} />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              !items &&
              !error &&
              !busy && (
                <p role="status" className="p-3 text-sm">
                  Loading saved notes…
                </p>
              )
            )}
          </div>
        ) : (
          <>
            {page && detail ? (
              <>
                <div className="flex shrink-0 flex-wrap items-center justify-between gap-1.5 border-b px-3 py-2">
                  {panel !== "concepts" && (
                    <div className="flex items-center gap-1.5">
                      <PageNavigation
                        page={page.number}
                        total={detail.pages.length}
                        onPage={(number) => setIndex(number - 1)}
                      />
                      {panel === "pdf" && (
                        <PdfZoom zoomed={zoomed} onChange={resizePreview} />
                      )}
                    </div>
                  )}
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      className={action}
                      onClick={() =>
                        showPanel(panel === "pdf" ? "text" : "pdf")
                      }
                    >
                      {panel === "pdf" ? "Extracted text" : "Original PDF"}
                    </button>
                    {panel !== "concepts" && (
                      <button
                        type="button"
                        className={primary}
                        onClick={() => showPanel("concepts")}
                      >
                        Key concepts
                      </button>
                    )}
                  </div>
                </div>
                <div
                  className="min-h-0 overflow-auto bg-muted p-3 text-sm"
                  tabIndex={0}
                  ref={scroll}
                >
                  {panel === "concepts" && (
                    <NoteConcepts
                      key={selected.id}
                      detail={detail}
                      enabled={enabled}
                      blocked={!!busy || !!error || confirm}
                      onAnalyze={(language) => void analyze(selected, language)}
                      onPage={(number) => {
                        const position = detail.pages.findIndex(
                          (p) => p.number === number,
                        );
                        if (position >= 0) {
                          setIndex(position);
                          showPanel("pdf");
                        }
                      }}
                    />
                  )}
                  {previewed && (
                    <PdfPage
                      key={selected.id}
                      id={selected.id}
                      number={page.number}
                      visible={panel === "pdf"}
                      zoomed={zoomed}
                    />
                  )}
                  {panel === "text" && (
                    <div
                      className="rounded-xl bg-card p-4 leading-relaxed whitespace-pre-wrap break-words"
                      dir="auto"
                    >
                      {page.needsOcr && (
                        <p className="mb-2 font-medium">
                          This page may need optical character recognition to
                          read all the text.
                        </p>
                      )}
                      {page.text || "No embedded text on this page."}
                    </div>
                  )}
                </div>
              </>
            ) : (
              !error && (
                <p role="status" className="p-4 text-sm">
                  Opening notes…
                </p>
              )
            )}
            <footer className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t p-3">
              {confirm ? (
                <>
                  <p role="alert" className="w-full text-sm">
                    Permanently delete this PDF, extracted text and concepts?
                    Provider requests already sent may still be billed.
                  </p>
                  <button
                    type="button"
                    className={action}
                    disabled={!!busy}
                    onClick={() => setConfirm(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className={primary + " bg-destructive"}
                    disabled={!!busy}
                    onClick={() => void remove(selected)}
                  >
                    Delete PDF
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className={action + " text-destructive"}
                    disabled={!!busy}
                    onClick={() => setConfirm(true)}
                  >
                    <Trash2 size={15} />
                    Delete notes
                  </button>
                  <button
                    type="button"
                    className={primary}
                    disabled={!page || !!busy}
                    onClick={() => {
                      if (detail)
                        onChange(attachNotes(detail, selected, attached));
                      onClose();
                    }}
                  >
                    Attach notes
                  </button>
                </>
              )}
            </footer>
          </>
        )}
      </div>
    </dialog>
  );
}
