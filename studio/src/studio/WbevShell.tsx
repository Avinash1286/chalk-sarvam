import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock3,
  Images,
  Route,
  ChartNoAxesColumnIncreasing,
  Loader2,
  LogOut,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Search,
  Settings2,
  Trash2,
  User,
  X,
} from "lucide-react";
import type { VideoJob } from "./api";
import { isActive, statusLabel } from "./jobPresentation";
export type StudioView = "chat" | "gallery" | "paths" | "progress" | "settings";
export function BrandMark({
  className = "",
  size = 28,
}: {
  className?: string;
  size?: number;
}) {
  return (
    <img
      src="/favicon.svg?v=2"
      alt=""
      width={size}
      height={size}
      className={"shrink-0 " + className}
      aria-hidden="true"
    />
  );
}
export function StatusMark({ job }: { job: VideoJob }) {
  const Icon = isActive(job)
    ? Clock3
    : job.status === "failed"
      ? AlertTriangle
      : CheckCircle2;
  return (
    <span
      className={
        "flex shrink-0 items-center " +
        (isActive(job)
          ? "text-amber-700"
          : job.status === "failed"
            ? "text-destructive"
            : "text-emerald-700")
      }
      title={statusLabel(job)}
    >
      <Icon className="size-3.5" aria-hidden="true" />
      <span className="sr-only">Status: {statusLabel(job)}</span>
    </span>
  );
}
interface Props {
  jobs: VideoJob[] | undefined;
  activeJobId: string | null;
  view: StudioView;
  collapsed: boolean;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onToggleCollapse: () => void;
  onNewChat: () => void;
  onSelectChat: (id: string) => void;
  onDeleteChat: (job: VideoJob) => void;
  onOpenPaths: () => void;
  onOpenProgress: () => void;
  onOpenGallery: () => void;
  onOpenSettings: () => void;
  userLabel: string;
  onLogout: () => void;
}
export function Sidebar({
  jobs,
  activeJobId,
  view,
  collapsed,
  mobileOpen,
  onCloseMobile,
  onToggleCollapse,
  onNewChat,
  onSelectChat,
  onDeleteChat,
  onOpenPaths,
  onOpenProgress,
  onOpenGallery,
  onOpenSettings,
  userLabel,
  onLogout,
}: Props) {
  const [query, setQuery] = useState("");
  const searchId = useId();
  const sidebarRef = useRef<HTMLElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const count = jobs?.filter((job) => job.status === "ready").length ?? 0;
  useEffect(() => {
    if (!mobileOpen) return;
    const previous =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    const frame = requestAnimationFrame(() => closeRef.current?.focus());
    function keydown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onCloseMobile();
        return;
      }
      if (event.key !== "Tab") return;
      const elements = Array.from(
        sidebarRef.current?.querySelectorAll<HTMLElement>(
          "a[href],button:not([disabled]),input:not([disabled])",
        ) ?? [],
      ).filter((el) => el.getClientRects().length);
      const first = elements[0],
        last = elements.at(-1);
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    }
    document.addEventListener("keydown", keydown);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("keydown", keydown);
      previous?.focus();
    };
  }, [mobileOpen, onCloseMobile]);
  const [dayStart] = useState(() => {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return today.getTime();
  });
  const groups = useMemo(() => {
    const filtered = (jobs ?? []).filter((job) =>
      (job.title + " " + job.topic)
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
    );
    return [
      {
        label: "Today",
        jobs: filtered.filter((job) => Date.parse(job.created_at) >= dayStart),
      },
      {
        label: "Earlier",
        jobs: filtered.filter((job) => Date.parse(job.created_at) < dayStart),
      },
    ];
  }, [jobs, query, dayStart]);
  const rail =
    "flex size-11 items-center justify-center rounded-xl text-sidebar-foreground/80 transition-colors hover:bg-sidebar-accent";
  if (collapsed && !mobileOpen)
    return (
      <aside
        id="studio-sidebar"
        aria-label="Studio navigation"
        className="hidden h-full w-[60px] shrink-0 flex-col items-center gap-2 border-r border-sidebar-border bg-sidebar py-3 md:flex"
      >
        <button
          type="button"
          onClick={onToggleCollapse}
          className={"mb-1 " + rail}
          aria-label="Expand sidebar"
        >
          <BrandMark size={30} />
        </button>
        <button
          type="button"
          title="New chat"
          aria-label="New chat"
          onClick={onNewChat}
          className={rail}
        >
          <Plus className="size-5" />
        </button>
        <button
          type="button"
          title="Learning paths"
          aria-label="Learning paths"
          onClick={onOpenPaths}
          className={rail + (view === "paths" ? " bg-sidebar-accent" : "")}
        >
          <Route className="size-5" />
        </button>
        <button
          type="button"
          title="My learning"
          aria-label="My learning"
          onClick={onOpenProgress}
          className={rail + (view === "progress" ? " bg-sidebar-accent" : "")}
        >
          <ChartNoAxesColumnIncreasing className="size-5" />
        </button>
        <button
          type="button"
          title="Gallery"
          aria-label="Gallery"
          onClick={onOpenGallery}
          className={rail + (view === "gallery" ? " bg-sidebar-accent" : "")}
        >
          <Images className="size-5" />
        </button>
        <button
          type="button"
          title="Expand sidebar"
          aria-label="Expand sidebar"
          onClick={onToggleCollapse}
          className={rail}
        >
          <PanelLeftOpen className="size-5" />
        </button>
        <button
          type="button"
          title="Settings"
          aria-label="Settings"
          onClick={onOpenSettings}
          className={
            "mt-auto " +
            rail +
            (view === "settings" ? " bg-sidebar-accent" : "")
          }
        >
          <Settings2 className="size-5" />
        </button>
      </aside>
    );
  return (
    <>
      <button
        type="button"
        aria-label="Close navigation"
        aria-hidden={!mobileOpen}
        tabIndex={mobileOpen ? 0 : -1}
        onClick={onCloseMobile}
        className={
          "fixed inset-0 z-40 bg-foreground/30 backdrop-blur-[1px] transition-opacity md:hidden " +
          (mobileOpen
            ? "pointer-events-auto opacity-100"
            : "pointer-events-none opacity-0")
        }
      />
      <aside
        ref={sidebarRef}
        id="studio-sidebar"
        role={mobileOpen ? "dialog" : undefined}
        aria-modal={mobileOpen || undefined}
        aria-label="Studio navigation"
        className={
          "fixed inset-y-0 left-0 z-50 flex h-dvh w-[min(88vw,320px)] shrink-0 flex-col border-r border-sidebar-border bg-sidebar shadow-2xl transition-transform duration-200 md:static md:z-auto md:h-full md:w-[272px] md:translate-x-0 md:shadow-none " +
          (mobileOpen
            ? "visible translate-x-0"
            : "invisible -translate-x-full md:visible")
        }
      >
        <div className="flex min-h-14 items-center gap-2 px-4 pb-1 pt-2 md:pt-4">
          <BrandMark size={30} />
          <span className="text-lg font-semibold tracking-tight text-sidebar-foreground">
            Chalk AI
          </span>
          <button
            type="button"
            ref={closeRef}
            onClick={onCloseMobile}
            className="ml-auto flex size-11 items-center justify-center rounded-xl text-muted-foreground hover:bg-accent md:hidden"
            aria-label="Close navigation"
          >
            <X className="size-5" />
          </button>
          <button
            type="button"
            onClick={onToggleCollapse}
            className="ml-auto hidden size-9 items-center justify-center rounded-md text-muted-foreground hover:bg-accent md:inline-flex"
            aria-label="Collapse sidebar"
          >
            <PanelLeftClose className="size-4" />
          </button>
        </div>
        <div className="flex max-h-[44dvh] shrink-0 flex-col gap-2 overflow-y-auto px-3 pt-3 pb-1 [&>button]:shrink-0">
          <button
            type="button"
            onClick={onNewChat}
            className="flex h-11 items-center justify-start gap-2 rounded-xl border border-border bg-card px-4 text-sm font-medium shadow-sm hover:bg-accent"
          >
            <Plus className="size-4" />
            New chat
          </button>
          <button
            type="button"
            onClick={onOpenPaths}
            aria-current={view === "paths" ? "page" : undefined}
            className={
              "flex h-11 items-center gap-2 rounded-xl border bg-card px-3 text-sm font-medium shadow-sm hover:bg-accent " +
              (view === "paths" ? "ring-2 ring-ring" : "")
            }
          >
            <Route className="size-4" />
            Learning paths
          </button>
          <button
            type="button"
            onClick={onOpenProgress}
            aria-current={view === "progress" ? "page" : undefined}
            className={
              "flex h-11 items-center gap-2 rounded-xl border bg-card px-3 text-sm font-medium shadow-sm hover:bg-accent " +
              (view === "progress" ? "ring-2 ring-ring" : "")
            }
          >
            <ChartNoAxesColumnIncreasing className="size-4" />
            My learning
          </button>
          <button
            type="button"
            onClick={onOpenGallery}
            aria-current={view === "gallery" ? "page" : undefined}
            className={
              "flex h-11 items-center gap-2 rounded-xl border border-border bg-card px-3 text-sm font-medium shadow-sm transition-colors hover:bg-accent " +
              (view === "gallery" ? "ring-2 ring-ring" : "")
            }
          >
            <Images className="size-4" />
            Gallery
            {count > 0 && (
              <span className="ml-auto rounded-full bg-secondary px-2 py-0.5 text-xs text-muted-foreground">
                {count}
              </span>
            )}
          </button>
        </div>
        <div className="px-3 pt-3">
          <label htmlFor={searchId} className="sr-only">
            Search your chats
          </label>
          <div className="flex h-11 items-center gap-2 rounded-lg border border-border bg-card px-2.5 focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-1">
            <Search className="size-4 shrink-0 text-muted-foreground" />
            <input
              id={searchId}
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search chats"
              className="h-full min-w-0 w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground"
            />
          </div>
        </div>
        <div className="scrollbar-thin mt-2 flex-1 overflow-y-auto px-3 pb-2">
          {jobs === undefined ? (
            <div
              role="status"
              className="flex items-center gap-2 px-2.5 py-4 text-sm text-muted-foreground"
            >
              <Loader2 className="size-4 animate-spin" />
              Loading…
            </div>
          ) : groups.every((group) => !group.jobs.length) ? (
            <div className="flex flex-col items-center gap-2 px-4 py-10 text-center text-sm text-muted-foreground">
              {query ? (
                <Search className="size-5" />
              ) : (
                <MessageSquare className="size-5" />
              )}
              <span>
                {query
                  ? "No chats match your search."
                  : "No chats yet. Start one above."}
              </span>
            </div>
          ) : (
            groups.map(
              (group) =>
                group.jobs.length > 0 && (
                  <div key={group.label} className="mb-2">
                    <div className="px-2.5 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                      {group.label}
                    </div>
                    <div className="flex flex-col gap-0.5">
                      {group.jobs.map((job) => {
                        const isCurrent =
                          view === "chat" && activeJobId === job.id;
                        return (
                          <div
                            key={job.id}
                            className={
                              "group flex min-h-11 w-full items-center rounded-lg transition-colors " +
                              (isCurrent
                                ? "bg-sidebar-accent text-sidebar-accent-foreground"
                                : "text-sidebar-foreground/80 hover:bg-sidebar-accent/60")
                            }
                          >
                            <button
                              type="button"
                              onClick={() => onSelectChat(job.id)}
                              title={job.topic}
                              aria-current={isCurrent ? "page" : undefined}
                              aria-label={`${job.title || job.topic}. Status: ${statusLabel(job)}`}
                              className="flex min-h-11 min-w-0 flex-1 items-center gap-2 rounded-lg py-2 pl-2.5 pr-1.5 text-left text-sm"
                            >
                              <span className="truncate">
                                {job.title || job.topic}
                              </span>
                              <span className="ml-auto flex items-center">
                                <StatusMark job={job} />
                              </span>
                            </button>
                            <button
                              type="button"
                              onClick={() => onDeleteChat(job)}
                              aria-label={`Delete ${job.title || job.topic}`}
                              title="Delete video and chat"
                              className={
                                "mr-1 flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-opacity hover:bg-destructive/10 hover:text-destructive focus-visible:opacity-100 " +
                                (isCurrent
                                  ? "opacity-100"
                                  : "opacity-100 md:opacity-0 md:group-hover:opacity-100 md:group-focus-within:opacity-100")
                              }
                            >
                              <Trash2 className="size-3.5" aria-hidden="true" />
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ),
            )
          )}
        </div>
        <div className="border-t border-sidebar-border p-3">
          <button
            type="button"
            onClick={onOpenSettings}
            aria-current={view === "settings" ? "page" : undefined}
            className={
              "mb-2 flex min-h-11 w-full items-center gap-2 rounded-lg px-2 text-sm transition-colors hover:bg-sidebar-accent " +
              (view === "settings" ? "bg-sidebar-accent" : "")
            }
          >
            <Settings2 className="size-4" />
            Settings
          </button>
          <div className="flex items-center gap-2 rounded-lg px-2 py-1.5">
            <span className="flex size-8 items-center justify-center rounded-full bg-secondary text-secondary-foreground">
              <User className="size-4" />
            </span>
            <span className="truncate text-sm font-medium text-sidebar-foreground">
              {userLabel}
            </span>
            {
              <button
                onClick={onLogout}
                aria-label="Sign out"
                title="Sign out"
                className="ml-auto flex size-11 items-center justify-center rounded-xl text-muted-foreground hover:bg-sidebar-accent"
              >
                <LogOut className="size-4" />
              </button>
            }
          </div>
        </div>
      </aside>
    </>
  );
}
