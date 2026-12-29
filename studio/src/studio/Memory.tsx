import {
  createContext,
  useCallback,
  useContext,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Bookmark, Layers } from "lucide-react";
import { request } from "./api";
import type { Activity } from "./revision";

export type { Jump } from "./coachJump";
import type { Jump } from "./coachJump";
const Memory = createContext<{
  jump: Jump | null;
  save: (job: string, event: Activity) => Promise<boolean>;
  settled: () => Promise<unknown>;
  open: () => void;
} | null>(null);

export function useMemory() {
  const value = useContext(Memory);
  if (!value) throw new Error("Missing private study session.");
  return value;
}

// Held by one signed-in workspace. Leaving a lesson must not race the final
// exercise write. Nothing is queued in browser storage or retried on sign-in.
export function StudyMemory({
  jump,
  open,
  className,
  children,
}: {
  jump: Jump | null;
  open: () => void;
  className: string;
  children: ReactNode;
}) {
  const tail = useRef(Promise.resolve(true));
  const [error, setError] = useState(false);
  function save(job: string, event: Activity) {
    const key = crypto.randomUUID();
    tail.current = tail.current.then(async () => {
      try {
        await request(
          "jobs/" + encodeURIComponent(job) + "/revision",
          "POST",
          event,
          key,
        );
        return true;
      } catch {
        setError(true);
        return false;
      }
    });
    return tail.current;
  }
  const settled = useCallback(() => tail.current, []);
  return (
    <Memory.Provider value={{ jump, open, save, settled }}>
      <div className={className}>{children}</div>
      {error && (
        <div
          role="alert"
          className="fixed right-4 bottom-4 left-4 z-50 mx-auto flex max-w-md items-center justify-between gap-3 rounded-xl border bg-card p-4 text-sm shadow-lg"
        >
          Couldn’t confirm your last study update. Check My learning.
          <button
            type="button"
            className="font-semibold underline"
            onClick={() => setError(false)}
          >
            Dismiss
          </button>
        </div>
      )}
    </Memory.Provider>
  );
}

export function SaveForReview({ job, atMs }: { job: string; atMs?: number }) {
  const { save, open } = useMemory();
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const doubt = atMs !== undefined;
  const Icon = doubt ? Bookmark : Layers;
  const label = doubt ? "Save this doubt" : "Make flashcards";
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
      <button
        type="button"
        className="inline-flex min-h-10 items-center gap-2 rounded-xl border bg-card px-3 text-sm font-medium text-foreground hover:bg-muted disabled:opacity-50"
        disabled={saving}
        onClick={async () => {
          if (saved) return open();
          setSaving(true);
          setSaved(
            await save(
              job,
              doubt ? { kind: "doubt", atMs } : { kind: "scene" },
            ),
          );
          setSaving(false);
        }}
      >
        <Icon size={15} aria-hidden />
        {saved ? "Open My learning" : saving ? "Saving…" : label}
      </button>
      <span role="status">
        {saved
          ? "Saved for review."
          : doubt
            ? "Saves the time only. Your question stays private."
            : "One recall card per scene."}
      </span>
    </div>
  );
}
