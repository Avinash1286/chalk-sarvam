import { useEffect, useState } from "react";
import { CalendarClock } from "lucide-react";
import { request } from "./api";
import { activityNames, type Activity } from "./revision";

type Brief =
  | { enabled: false }
  | {
      enabled: true;
      minute: number;
      timezone: string;
      next: number;
      until: number;
      preparedAt: number | null;
      items: {
        job: string;
        title: string;
        scene: number;
        atMs: number;
        weak: boolean;
        kind: Activity["kind"];
      }[];
    };

function schedule(time: string) {
  const [hours, minutes] = time.split(":").map(Number);
  const today = new Date();
  // Use local calendar dates, not repeated 24-hour offsets across DST changes.
  const slots = Array.from({ length: 31 }, (_, offset) =>
    new Date(
      today.getFullYear(),
      today.getMonth(),
      today.getDate() + offset,
      hours,
      minutes,
    ).getTime(),
  );
  return {
    minute: hours * 60 + minutes,
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    slots,
  };
}

export function Briefing({
  openLesson,
}: {
  openLesson: (job: string, atMs: number) => void;
}) {
  const [brief, setBrief] = useState<Brief>();
  const [time, setTime] = useState("08:00");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const next = brief?.enabled ? brief.next : null;
  useEffect(() => {
    if (busy) return;
    let active = true;
    let timer: number;
    async function load() {
      try {
        const data = await request<Brief>("briefing");
        if (!active) return;
        setBrief(data);
        setError(false);
      } catch {
        if (active) setError(true);
      }
    }
    const refresh = () => {
      if (document.visibilityState === "visible") {
        window.clearTimeout(timer);
        void load();
      }
    };
    if (!brief) void load();
    else if (next)
      timer = window.setTimeout(
        load,
        Math.max(30000, next - Date.now() + 1000),
      );
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active = false;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [busy, brief, next]);

  async function change() {
    if (busy || !brief) return;
    setBusy(true);
    setError(false);
    try {
      setBrief(
        await request<Brief>(
          "briefing",
          brief.enabled ? "DELETE" : "PUT",
          brief.enabled ? undefined : schedule(time),
        ),
      );
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  if (!brief) return null;
  const button =
    "rounded-lg border bg-card px-3 py-2 text-xs font-medium hover:bg-muted disabled:opacity-50";
  return (
    <div className="border-t pt-3 text-sm">
      {brief.enabled ? (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-2 font-medium">
              <CalendarClock size={16} />
              Daily review
            </span>
            <button
              type="button"
              className={button}
              disabled={busy}
              onClick={change}
            >
              Pause daily review
            </button>
          </div>
          <div className="mt-1 text-xs text-muted-foreground">
            {String(Math.floor(brief.minute / 60)).padStart(2, "0")}:
            {String(brief.minute % 60).padStart(2, "0")} · {brief.timezone} ·
            Ends{" "}
            {new Date(brief.until).toLocaleDateString(undefined, {
              month: "short",
              day: "numeric",
            })}
          </div>
          {brief.items.map((item, i) => (
            <button
              type="button"
              key={i}
              className="mt-2 block w-full rounded-xl bg-muted p-3 text-left hover:underline"
              onClick={() => openLesson(item.job, item.atMs)}
            >
              <span className="text-xs text-muted-foreground">
                {item.weak ? "Try again · " : ""}
                {activityNames[item.kind]} · Scene {item.scene}
              </span>
              <span className="block font-medium">{item.title}</span>
            </button>
          ))}
          {!brief.items.length && (
            <p className="mt-2">
              {brief.preparedAt
                ? "No items left in today’s review."
                : "Your first review will appear here at the scheduled time."}
            </p>
          )}
        </>
      ) : (
        <details>
          <summary className="cursor-pointer font-medium">Daily review</summary>
          <p className="my-2 text-xs text-muted-foreground">
            Revisit up to three due activities here each day for 30 days. Local
            time, no notifications or generation.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <input
              className="rounded-lg border bg-card px-2 py-1"
              type="time"
              aria-label="Daily review time"
              value={time}
              disabled={busy}
              onChange={(e) => setTime(e.target.value)}
            />
            <button
              type="button"
              disabled={busy || !time}
              onClick={change}
              className={button}
            >
              Enable daily review
            </button>
          </div>
        </details>
      )}
      {error && (
        <p className="mt-2 text-xs text-destructive" role="alert">
          Couldn’t refresh daily review. Reopen My learning to check.
        </p>
      )}
    </div>
  );
}
