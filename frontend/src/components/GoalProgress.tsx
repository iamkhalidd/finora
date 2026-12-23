import { naira, todayInput } from "@/lib/format";
import { goalProgress } from "@/lib/goals";
import type { Goal } from "@/lib/types";

/** Name, bar and what's left: the same summary on Overview and Goals. */
export default function GoalProgress({ goal }: { goal: Goal }) {
  const p = goalProgress(goal, todayInput());
  return (
    <div className="flex flex-col gap-2 min-w-0">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-sm font-bold truncate">{goal.name}</p>
        <span className="text-sm font-extrabold tabular-nums">{p.pct}%</span>
      </div>
      <div
        role="progressbar" aria-valuenow={p.pct} aria-valuemin={0} aria-valuemax={100} aria-label={`${goal.name} progress`}
        className="h-2 rounded-full bg-surface-2 overflow-hidden"
      >
        <div className="h-full rounded-full bg-primary transition-all duration-500" style={{ width: `${p.pct}%` }} />
      </div>
      <p className="text-xs text-muted">
        <span className="tabular-nums">{naira(goal.saved)}</span> of <span className="tabular-nums">{naira(goal.target)}</span>
        {p.done ? " · You made it" : p.late ? <span className="text-warn font-semibold"> · Past its date</span> : p.perMonth ? ` · save ${naira(p.perMonth)} a month` : ""}
      </p>
    </div>
  );
}
