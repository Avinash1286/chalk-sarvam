import { useState } from "react";
import { request } from "./api";

export type Goal = {
  goal: string;
  dailyMinutes: number;
  deadline?: string;
  timezone?: string;
};
export function StudyGoal({
  value,
  onChange,
}: {
  value?: Goal | null;
  onChange: (goal: Goal) => void;
}) {
  const [editing, edit] = useState(false);
  const [error, report] = useState("");
  const [busy, working] = useState(false);
  if (!editing)
    return (
      <button
        className="text-left text-xs font-medium rounded-lg bg-muted hover:underline px-3 py-2"
        type="button"
        onClick={() => edit(true)}
      >
        {value
          ? value.goal +
            " · " +
            value.dailyMinutes +
            " min/day" +
            (value.deadline ? " · " + value.deadline : "")
          : "Set a study goal"}
      </button>
    );
  return (
    <form
      className="bg-muted/50 rounded-xl p-3 space-y-3 text-sm"
      onSubmit={async (e) => {
        e.preventDefault();
        if (busy) return;
        const fields = new FormData(e.currentTarget);
        working(true);
        report("");
        try {
          const result = await request<Goal>("coach/goal", "PUT", {
            goal: fields.get("goal"),
            dailyMinutes: Number(fields.get("minutes")),
            deadline: fields.get("deadline") || undefined,
            timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
          });
          onChange(result);
          edit(false);
        } catch {
          report("Couldn’t save that goal. Check the details and try again.");
        } finally {
          working(false);
        }
      }}
    >
      <label className="block">
        My goal
        <input
          name="goal"
          defaultValue={value?.goal}
          required
          maxLength={350}
          placeholder="Understand why shadows change size"
          className="block w-full p-2 rounded-lg border bg-card mt-1"
        />
      </label>
      <div className="flex gap-3 flex-wrap">
        <label>
          Minutes per day
          <input
            name="minutes"
            type="number"
            required
            min={1}
            max={1440}
            defaultValue={value?.dailyMinutes ?? 15}
            className="block w-28 p-2 rounded-lg border bg-card mt-1"
          />
        </label>
        <label>
          Deadline (optional)
          <input
            name="deadline"
            type="date"
            defaultValue={value?.deadline}
            className="block p-2 rounded-lg border bg-card mt-1"
          />
        </label>
      </div>
      {error && <p role="alert">{error}</p>}
      <button
        type="submit"
        disabled={busy}
        className="rounded-xl bg-primary text-primary-foreground px-4 py-2"
      >
        Save goal
      </button>
      <button
        type="button"
        disabled={busy}
        className="px-4 py-2"
        onClick={() => edit(false)}
      >
        Cancel
      </button>
    </form>
  );
}
