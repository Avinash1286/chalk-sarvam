import { useRef, useState } from "react";
import { request } from "./api";
import type { Goal } from "./StudyGoal";

type Step = {
  chapter: number;
  title: string;
  kind: string;
  minutes: number;
  jobId: string | null;
  atMs: number | null;
};
export type Plan = {
  kind: "plan";
  title: string;
  goal: Goal;
  level: string;
  language: string;
  schedule: {
    pathId: string | null;
    feasible: boolean;
    minimumDailyMinutes: number | null;
    finishDate: string | null;
    days: { date: string; minutes: number; activities: Step[] }[];
  };
};
const verbs: Record<string, string> = {
  lesson: "Study",
  diagnostic: "Predict",
  practice: "Practise",
  recap: "Recap",
  review: "Review",
  teachback: "Teach back",
};
export function CoachPlan({
  plan,
  openLesson,
  openPath,
  canCreate,
  onGoal,
}: {
  plan: Plan;
  openLesson: (job: string, at: number) => void;
  openPath: (id: string) => void;
  canCreate: boolean;
  onGoal: (g: Goal) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [note, notify] = useState("");
  const key = useRef(crypto.randomUUID());
  const { pathId, days, feasible, minimumDailyMinutes } = plan.schedule;
  const save = async (create: boolean) => {
    if (busy) return;
    if (
      create &&
      !confirm(
        "Create a detailed learning path using Sarvam credits? Video generation is separate.",
      )
    )
      return;
    setBusy(true);
    try {
      const result = await request<Goal>("coach/goal", "PUT", {
        ...plan.goal,
        timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      });
      onGoal(result);
      notify("Study goal saved.");
      if (create) {
        const path = await request<{ id: string }>(
          "paths",
          "POST",
          { goal: plan.goal.goal, level: plan.level, language: plan.language },
          key.current,
        );
        openPath(path.id);
      }
    } catch {
      notify(
        "Couldn’t complete this request. Check My learning before trying again.",
      );
    } finally {
      setBusy(false);
    }
  };
  return (
    <article className="rounded-2xl bg-muted/50 p-4 space-y-3">
      <h3 className="font-semibold">{plan.title}</h3>
      {!feasible && (
        <p className="text-sm">
          {minimumDailyMinutes
            ? "To finish on time, allow about " +
              minimumDailyMinutes +
              " minutes a day."
            : "The deadline has passed. Choose a later date."}
        </p>
      )}
      {!pathId && (
        <p className="text-xs text-muted-foreground">
          Draft outline · About five minutes per new lesson, plus practice.
          Creating a full path adds assessment questions and may refine the
          outline.
        </p>
      )}
      {!days.length && (
        <p className="text-sm">
          No scheduled steps left. Try explaining the idea from memory.
        </p>
      )}
      {days.map((d, i) => (
        <details key={d.date} open={i === 0} className="text-sm">
          <summary className="cursor-pointer font-medium">
            {d.date} · {d.minutes} min
          </summary>
          <ol className="pl-4 pt-2 space-y-2">
            {d.activities.map((step, j) => {
              const label =
                (verbs[step.kind] || "Study") +
                " · " +
                step.title +
                " · " +
                step.minutes +
                " min";
              return (
                <li key={j}>
                  {step.jobId &&
                  ["review", "lesson", "recap"].includes(step.kind) ? (
                    <button
                      className="underline underline-offset-4 text-left"
                      type="button"
                      onClick={() => openLesson(step.jobId!, step.atMs ?? 0)}
                    >
                      {label}
                    </button>
                  ) : (
                    label
                  )}
                </li>
              );
            })}
          </ol>
        </details>
      ))}
      <div className="flex flex-wrap gap-2 text-sm">
        <button
          type="button"
          disabled={busy}
          onClick={() => save(false)}
          className="rounded-xl border bg-card px-3 py-2"
        >
          Save study goal
        </button>
        {pathId ? (
          <button
            type="button"
            onClick={() => openPath(pathId)}
            className="underline"
          >
            Continue path
          </button>
        ) : (
          canCreate && (
            <button
              type="button"
              disabled={busy}
              onClick={() => save(true)}
              className="rounded-xl bg-primary text-primary-foreground px-3 py-2"
            >
              Create full path · Uses credits
            </button>
          )
        )}
      </div>
      {note && (
        <p role="status" className="text-xs">
          {note}
        </p>
      )}
    </article>
  );
}
