import type { Goal } from "@/lib/types";

/** Whole months from now until the deadline, counting this one. Null without a deadline, 0 once it has passed. */
export function monthsLeft(deadline: string | null, today: string): number | null {
  if (!deadline) return null;
  if (deadline < today) return 0;
  const [y, m] = deadline.split("-").map(Number);
  const [ty, tm] = today.split("-").map(Number);
  return (y - ty) * 12 + (m - tm) + 1;
}

export function goalProgress(goal: Goal, today: string) {
  const left = Math.max(goal.target - goal.saved, 0);
  const months = monthsLeft(goal.deadline, today);
  return {
    // Never round up to 100% before the money is there
    pct: left === 0 ? 100 : Math.min(Math.floor((goal.saved / goal.target) * 100), 99),
    left,
    done: left === 0,
    late: left > 0 && months === 0,
    perMonth: left > 0 && months ? Math.ceil(left / months) : null,
  };
}
