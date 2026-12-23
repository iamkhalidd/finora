"use client";

import { useCallback, useState } from "react";
import Icon from "@/components/ui/Icon";
import PageHeader, { HeaderButton } from "@/components/ui/PageHeader";
import BottomSheet from "@/components/ui/BottomSheet";
import GoalProgress from "@/components/GoalProgress";
import { AmountInput, ConfirmDelete, Field, Segmented } from "@/components/ui/Controls";
import { EmptyState, ErrorState, FormError, SkeletonRows } from "@/components/ui/States";
import { useGoalMutations, useGoals } from "@/hooks/useGoals";
import { errorMessage, naira, shortDate, todayInput } from "@/lib/format";
import type { Goal } from "@/lib/types";

const MOST = 1e12; // the most the API accepts

type Sheet = { mode: "new" } | { mode: "edit"; goal: Goal } | { mode: "money"; goal: Goal } | null;

export default function GoalsPage() {
  const { data: goals, isLoading, isError, refetch } = useGoals();
  const { create, update, addEntry, removeEntry, remove } = useGoalMutations();

  const [sheet, setSheet] = useState<Sheet>(null);
  const [name, setName] = useState("");
  const [amount, setAmount] = useState("");
  const [deadline, setDeadline] = useState("");
  const [direction, setDirection] = useState<"in" | "out">("in");
  const [error, setError] = useState("");
  const close = useCallback(() => setSheet(null), []);

  const openForm = (goal?: Goal) => {
    setSheet(goal ? { mode: "edit", goal } : { mode: "new" });
    setName(goal?.name ?? "");
    setAmount(goal ? String(goal.target) : "");
    setDeadline(goal?.deadline ?? "");
    setError("");
  };
  const openMoney = (goal: Goal) => {
    setSheet({ mode: "money", goal });
    setAmount("");
    setDirection("in");
    setError("");
  };

  const attempt = async (work: () => Promise<unknown>) => {
    try {
      await work();
      close();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const save = () => {
    const value = parseFloat(amount);
    if (value > MOST) return setError("That amount is too large.");
    if (sheet?.mode === "money") {
      if (!(value > 0)) return setError("Enter an amount greater than zero.");
      return attempt(() => addEntry.mutateAsync({ id: sheet.goal.id, amount: direction === "in" ? value : -value }));
    }
    if (!name.trim()) return setError("Give your goal a name.");
    if (!(value >= 1)) return setError("Enter how much you need.");
    const payload = { name, target: value, deadline: deadline || null };
    return attempt(() => (sheet?.mode === "edit" ? update.mutateAsync({ id: sheet.goal.id, ...payload }) : create.mutateAsync(payload)));
  };

  const undoEntry = async (id: number, entryId: number) => {
    setError("");
    try {
      await removeEntry.mutateAsync({ id, entryId });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const list = goals ?? [];
  // The sheet keeps the goal as it was when opened; entries can change while it's open
  const moneyGoal = sheet?.mode === "money" ? list.find((g) => g.id === sheet.goal.id) ?? sheet.goal : null;
  const saved = list.reduce((s, g) => s + g.saved, 0);
  const target = list.reduce((s, g) => s + g.target, 0);
  const busy = create.isPending || update.isPending || addEntry.isPending;

  return (
    <>
      <PageHeader title="Goals" back="/dashboard" right={<HeaderButton icon="add" label="New goal" onClick={() => openForm()} />} />

      <div className="px-4 pb-4">
        {isLoading ? (
          <SkeletonRows count={3} />
        ) : isError ? (
          <ErrorState onRetry={() => refetch()} />
        ) : list.length === 0 ? (
          <div className="card">
            <EmptyState
              icon="savings"
              title="Save towards something"
              description="Rent, a laptop, December. Set a target and see how much to put aside each month."
              action={{ label: "Create a goal", onClick: () => openForm() }}
            />
          </div>
        ) : (
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.6fr)] lg:items-start">
            <section className="hero p-5 lg:p-6">
              <p className="text-sm font-semibold text-hero-muted">Saved so far</p>
              <p className="figure text-[38px] leading-[1.05] mt-1">{naira(saved)}</p>
              <p className="text-sm text-hero-muted">of {naira(target)} across {list.length} goal{list.length === 1 ? "" : "s"}</p>
              <p className="text-xs text-hero-muted mt-4">Finora only keeps count. The money stays wherever you save it.</p>
            </section>

            <section className="grid gap-3 sm:grid-cols-2 sm:items-start">
              {list.map((g) => (
                <article key={g.id} className="card p-4 flex flex-col gap-4">
                  <GoalProgress goal={g} />
                  {g.entries.length > 0 && (
                    <ul className="flex flex-col gap-1.5 text-xs">
                      {g.entries.slice(0, 3).map((e) => (
                        <li key={e.id} className="flex justify-between">
                          <span className="text-muted">{e.amount > 0 ? "Added" : "Taken out"} {shortDate(e.date)}</span>
                          <span className="font-bold tabular-nums">{naira(e.amount, { sign: true })}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="flex gap-2">
                    <button onClick={() => openMoney(g)} className="btn-ghost flex-1 py-2.5 text-sm">
                      <Icon name="add" size={18} /> Update savings
                    </button>
                    <button onClick={() => openForm(g)} aria-label={`Edit ${g.name}`} className="btn-ghost w-11 px-0 py-2.5">
                      <Icon name="edit" size={18} />
                    </button>
                  </div>
                </article>
              ))}
            </section>
          </div>
        )}
      </div>

      <BottomSheet open={sheet !== null} onClose={close} title={sheet?.mode === "money" ? sheet.goal.name : sheet?.mode === "edit" ? "Edit goal" : "New goal"}>
        <form onSubmit={(e) => { e.preventDefault(); save(); }} className="flex flex-col gap-4">
          {moneyGoal ? (
            <>
              <Segmented
                value={direction}
                onChange={setDirection}
                options={[{ value: "in", label: "Add money" }, { value: "out", label: "Take out" }]}
              />
              <Field label="Amount" htmlFor="entry" hint={`${naira(moneyGoal.saved)} saved so far.`}>
                <AmountInput id="entry" value={amount} onChange={setAmount} placeholder="e.g. 20,000" autoFocus />
              </Field>
            </>
          ) : (
            <>
              <Field label="What are you saving for?" htmlFor="goal-name">
                <input id="goal-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={60} placeholder="e.g. New laptop" autoComplete="off" autoFocus className="input" />
              </Field>
              <Field label="How much do you need?" htmlFor="goal-target">
                <AmountInput id="goal-target" value={amount} onChange={setAmount} placeholder="e.g. 600,000" />
              </Field>
              <Field label="By when? (optional)" htmlFor="goal-date" hint="With a date, you'll see how much to save each month.">
                <input
                  id="goal-date" type="date" value={deadline} onChange={(e) => setDeadline(e.target.value)} className="input"
                  min={sheet?.mode === "new" ? todayInput() : undefined}
                />
              </Field>
            </>
          )}
          <FormError message={error} />
          <button type="submit" disabled={busy} className="btn-primary">
            {sheet?.mode === "money" ? (direction === "in" ? "Add to savings" : "Take out") : sheet?.mode === "edit" ? "Save goal" : "Create goal"}
          </button>
          {moneyGoal && moneyGoal.entries.length > 0 && (
            <div>
              <p className="text-xs font-semibold text-muted mb-1">Entered by mistake? Remove it here.</p>
              <ul className="divide-y divide-line">
                {moneyGoal.entries.map((e) => (
                  <li key={e.id} className="flex items-center gap-3 text-sm">
                    <span className="flex-1 text-muted">{shortDate(e.date)}</span>
                    <span className="font-bold tabular-nums">{naira(e.amount, { sign: true })}</span>
                    <button
                      type="button" disabled={removeEntry.isPending} onClick={() => undoEntry(moneyGoal.id, e.id)}
                      aria-label={`Remove ${naira(e.amount, { sign: true })} from ${shortDate(e.date)}`}
                      className="w-11 h-11 -mr-3 flex items-center justify-center text-muted hover:text-expense"
                    >
                      <Icon name="delete" size={18} />
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {sheet?.mode === "edit" && (
            <ConfirmDelete label="Delete goal" pending={remove.isPending} onConfirm={() => attempt(() => remove.mutateAsync(sheet.goal.id))} />
          )}
        </form>
      </BottomSheet>
    </>
  );
}
