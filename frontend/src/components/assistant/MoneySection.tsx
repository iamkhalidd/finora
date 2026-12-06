"use client";

import Icon from "@/components/ui/Icon";
import { FormError } from "@/components/ui/States";
import { useAssistantMutations, useMoneyFromEmail } from "@/hooks/useAssistant";
import { errorMessage, naira } from "@/lib/format";
import type { MoneyItem, UpcomingMoney } from "@/lib/types";

function amount(item: MoneyItem): string {
  if (item.amount == null) return "";
  return item.currency === "NGN" ? naira(item.amount) : `${item.currency} ${item.amount.toFixed(2)}`;
}

// Dates come as YYYY-MM-DD; read them at midday so no time zone moves them a day
const day = (d: string) => new Date(`${d}T12:00:00`);

function when(d: string): string {
  const gap = Math.round((day(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  if (gap < 0) return `was due ${day(d).toLocaleDateString("en-NG", { day: "numeric", month: "short" })}`;
  if (gap === 0) return "today";
  if (gap === 1) return "tomorrow";
  return day(d).toLocaleDateString("en-NG", { weekday: "short", day: "numeric", month: "short" });
}

const PERIOD = { weekly: "Weekly", monthly: "Monthly", yearly: "Yearly" } as const;

function HideButton({ id, label }: { id: number; label: string }) {
  const { dismissMoney } = useAssistantMutations();
  return (
    <button
      onClick={() => dismissMoney.mutate(id)}
      disabled={dismissMoney.isPending}
      aria-label={label}
      title={label}
      className="w-8 h-8 -mr-1 rounded-full flex items-center justify-center text-faint hover:text-ink hover:bg-surface-2 shrink-0"
    >
      <Icon name="close" size={18} />
    </button>
  );
}

function UpcomingRow({ item }: { item: UpcomingMoney }) {
  const overdue = when(item.when).startsWith("was");
  const renewal = item.what === "renewal";
  return (
    <li className="px-4 py-3 flex items-center gap-3">
      <div className={`w-9 h-9 rounded-full flex items-center justify-center shrink-0 ${overdue ? "bg-expense/15 text-expense" : "bg-primary/15 text-primary"}`}>
        <Icon name={renewal ? "autorenew" : "schedule"} size={18} />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-bold truncate">{item.merchant || "Bill"}</p>
        <p className={`text-xs truncate ${overdue ? "text-expense" : "text-muted"}`}>
          {renewal ? `Renews ${when(item.when)}` : `${overdue ? "" : "Due "}${when(item.when)}`}
          {item.items ? ` · ${item.items}` : ""}
        </p>
      </div>
      <p className="text-sm font-bold tabular-nums shrink-0">{amount(item)}</p>
      {renewal ? (
        <span className="w-8 -mr-1 shrink-0" aria-hidden /> // keeps amounts in line with the bills
      ) : (
        <HideButton id={item.id} label={`Hide the ${item.merchant || ""} bill (paid or not yours)`} />
      )}
    </li>
  );
}

export default function MoneySection() {
  const money = useMoneyFromEmail();
  const data = money.data;
  if (money.isError) return <FormError message={errorMessage(money.error)} />;
  const empty = data && !data.upcoming.length && !data.subscriptions.length && !data.receipts.length;

  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-center gap-2 px-1">
        <Icon name="receipt_long" size={18} className="text-muted" />
        <h2 className="text-sm font-bold flex-1">Money from email</h2>
      </div>

      {!data ? (
        <p className="card px-4 py-6 text-sm text-muted text-center">Loading…</p>
      ) : empty ? (
        <p className="card px-4 py-4 text-sm text-muted">
          Receipts, bills and subscriptions from your email show up here. Receipts fill in what each bank
          transaction was for, and you&rsquo;ll hear about bills before they&rsquo;re due.
        </p>
      ) : (
        <>
          {data.upcoming.length > 0 && (
            <div className="card overflow-hidden">
              <p className="px-4 pt-3 pb-1 text-xs font-bold text-muted">Coming up this week</p>
              <ul className="divide-y divide-line">
                {data.upcoming.map((u) => <UpcomingRow key={`${u.what}-${u.id}`} item={u} />)}
              </ul>
            </div>
          )}

          {data.subscriptions.length > 0 && (
            <div className="card overflow-hidden">
              <div className="px-4 pt-3 pb-1 flex items-baseline gap-2">
                <p className="text-xs font-bold text-muted flex-1">Subscriptions</p>
                {data.monthly_total > 0 && (
                  <p className="text-xs text-muted"><span className="font-bold text-ink tabular-nums">{naira(data.monthly_total)}</span> a month</p>
                )}
              </div>
              <ul className="divide-y divide-line">
                {data.subscriptions.map((s) => (
                  <li key={s.id} className="px-4 py-3 flex items-center gap-3">
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-bold truncate">{s.merchant || "Subscription"}</p>
                      <p className="text-xs text-muted truncate">
                        {s.recurring ? PERIOD[s.recurring] : ""}
                        {s.next_charge ? ` · next ${when(s.next_charge)}` : ""}
                      </p>
                    </div>
                    <p className="text-sm font-bold tabular-nums shrink-0">{amount(s)}</p>
                    <HideButton id={s.id} label={`Stop tracking ${s.merchant || "this subscription"}`} />
                  </li>
                ))}
              </ul>
            </div>
          )}

          {data.receipts.length > 0 && (
            <div className="card overflow-hidden">
              <p className="px-4 pt-3 pb-1 text-xs font-bold text-muted">Recent receipts</p>
              <ul className="divide-y divide-line">
                {data.receipts.map((r) => (
                  <li key={r.id} className="px-4 py-3 flex items-center gap-3">
                    <div className="flex-1 min-w-0">
                      <p className="text-sm font-bold truncate">{r.merchant || "Receipt"}</p>
                      <p className="text-xs text-muted truncate">
                        {r.paid_on ? day(r.paid_on).toLocaleDateString("en-NG", { day: "numeric", month: "short" }) : ""}
                        {r.items ? ` · ${r.items}` : ""}
                      </p>
                      <p className={`text-xs mt-0.5 flex items-center gap-1 ${r.transaction_id ? "text-income" : "text-faint"}`}>
                        <Icon name={r.transaction_id ? "check_circle" : "hourglass_top"} size={14} />
                        {r.transaction_id ? "Added to its bank transaction" : "No bank transaction matched yet"}
                      </p>
                    </div>
                    <p className="text-sm font-bold tabular-nums shrink-0">{amount(r)}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </section>
  );
}
