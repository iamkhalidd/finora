"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import Icon from "@/components/ui/Icon";
import PageHeader from "@/components/ui/PageHeader";
import { MonthSwitcher } from "@/components/ui/Controls";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import PaceChart from "@/components/charts/PaceChart";
import TrendChart from "@/components/charts/TrendChart";
import UpcomingList from "@/components/UpcomingList";
import { useInsights } from "@/hooks/useInsights";
import { categoryIcon } from "@/lib/categories";
import { currentMonth, monthLabel, naira, shiftMonth, shortDate } from "@/lib/format";
import type { CategoryInsight, Insights, SafeToSpend } from "@/lib/types";

const name = (month: string) => monthLabel(month).split(" ")[0];
const daysIn = (month: string) => new Date(Number(month.slice(0, 4)), Number(month.slice(5)), 0).getDate();

function Hero({ data }: { data: Insights }) {
  const { forecast, income } = data;
  const kept = income - data.spent;
  const over = forecast && income > 0 ? forecast.total - income : 0;
  return (
    <section className="hero p-5 lg:p-7">
      <p className="text-sm font-semibold text-hero-muted">
        {forecast ? `Likely to spend in ${name(data.month)}` : `Spent in ${name(data.month)}${data.is_current ? " so far" : ""}`}
      </p>
      <p className="figure text-[40px] lg:text-[52px] leading-[1.05] mt-1">{naira(Math.round(forecast?.total ?? data.spent))}</p>
      <p className="text-sm text-hero-muted mt-1 text-balance pr-8 lg:pr-0">
        {forecast
          ? income > 0
            ? over > 0
              ? `${naira(Math.round(over))} more than the ${naira(income)} that came in`
              : `That leaves about ${naira(Math.round(-over))} of the ${naira(income)} that came in`
            : `${naira(data.spent)} of it is already spent`
          : data.is_current
            ? "A forecast appears after the first week"
            : income > 0
              ? kept >= 0 ? `You kept ${naira(kept)} of the ${naira(income)} that came in` : `${naira(-kept)} more than the ${naira(income)} that came in`
              : "No income logged that month"}
      </p>
      {forecast && (
        <p className="text-xs text-hero-muted mt-4">
          {forecast.basis === "history"
            ? `Spending so far, plus known bills and what you usually still spend (going by your last ${forecast.months === 1 ? "month" : `${forecast.months} months`}).`
            : "Based on your daily pace so far. It gets sharper once you have a full month."}
        </p>
      )}
    </section>
  );
}

function Stat({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div className="card p-4">
      <p className="text-xs text-muted font-semibold">{label}</p>
      <p className="figure text-xl lg:text-2xl mt-0.5 truncate">{value}</p>
      <p className="text-xs text-muted mt-0.5">{note}</p>
    </div>
  );
}

/** Shows its working: a figure people spend by shouldn't have to be taken on trust. */
function SafeCard({ safe }: { safe: SafeToSpend }) {
  if (safe.status !== "ok") {
    return (
      <div className="card p-4">
        <p className="text-sm font-bold">Safe to spend</p>
        <p className="text-sm text-muted mt-1">
          {safe.status === "no_pay"
            ? "Log your pay with the category Salary and you'll see how much you can spend each day until the next one."
            : `Your pay was expected around ${shortDate(safe.until)}. Log it when it lands and this starts again.`}
        </p>
      </div>
    );
  }
  const rows: [string, number][] = [
    [`Came in since ${shortDate(safe.since)}`, safe.received],
    ["Already spent", -safe.spent],
    ...safe.set_aside.map((a): [string, number] => [`${a.name} still to pay`, -a.amount]),
  ];
  return (
    <div className="card p-4">
      <p className="text-xs text-muted font-semibold">Safe to spend each day</p>
      <p className="figure text-2xl mt-0.5">{naira(Math.floor(safe.per_day))}</p>
      <p className="text-xs text-muted mt-0.5">
        {safe.left > 0
          ? `for ${safe.days_left} day${safe.days_left === 1 ? "" : "s"}, until your next pay around ${shortDate(safe.until)}`
          : `Nothing is left from your last pay. The next is due around ${shortDate(safe.until)}`}
      </p>
      <dl className="mt-3 pt-3 border-t border-line flex flex-col gap-1.5 text-sm">
        {rows.map(([label, amount]) => (
          <div key={label} className="flex justify-between gap-3">
            <dt className="text-muted">{label}</dt>
            <dd className="tabular-nums">{naira(amount)}</dd>
          </div>
        ))}
        <div className="flex justify-between gap-3 font-bold">
          <dt>Left</dt>
          <dd className="tabular-nums">{naira(safe.left)}</dd>
        </div>
      </dl>
      <p className="text-xs text-muted mt-3">
        {safe.not_counted > 0 && `${safe.not_counted} bill${safe.not_counted === 1 ? "" : "s"} without a naira amount ${safe.not_counted === 1 ? "isn't" : "aren't"} counted. `}
        Money you had before that pay, and what you put into goals, isn&apos;t counted.
      </p>
    </div>
  );
}

function Stats({ data }: { data: Insights }) {
  const prevName = name(shiftMonth(data.month, -1));
  const diff = data.spent - data.previous.spent_by_now;
  const before = data.previous.spent_by_now;
  return (
    <div className="grid grid-cols-2 gap-3 empty:hidden [&>:only-child]:col-span-2">
      {before > 0 && data.previous.complete && (
        <Stat
          label={data.is_current ? `Against ${prevName} by this day` : `Against ${prevName}`}
          value={diff === 0 ? "The same" : `${naira(Math.abs(diff))} ${diff > 0 ? "more" : "less"}`}
          note={`${naira(before)} then, ${naira(data.spent)} now`}
        />
      )}
      {!data.is_current && data.income > 0 && (
        <Stat
          label="Kept"
          value={`${Math.max(0, Math.round(((data.income - data.spent) / data.income) * 100))}%`}
          note={`of ${naira(data.income)} that came in`}
        />
      )}
    </div>
  );
}

function CategoryRow({ c, current }: { c: CategoryInsight; current: boolean }) {
  // During the month compare with the same days of earlier months, not with whole months
  const usual = c.usual_by_now;
  const diff = usual === null ? 0 : c.spent - usual;
  const waiting = current && c.regular && c.forecast !== null && Math.round(c.forecast) > Math.round(c.spent);
  // Small wobbles aren't news
  const notable = usual !== null && Math.abs(diff) >= Math.max(1000, usual * 0.1);
  return (
    <li className="flex items-center gap-3 px-4 py-3.5">
      <span className="w-10 h-10 rounded-full bg-surface-2 text-muted flex items-center justify-center shrink-0">
        <Icon name={categoryIcon(c.name)} size={20} />
      </span>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-bold truncate">{c.name}</p>
        <p className="text-xs text-muted">
          {waiting ? (c.spent > 0 ? "Partly paid this month" : "Not paid yet this month") : usual === null ? "Nothing earlier to compare with" : notable ? (
            <>
              <b className="text-ink">{naira(Math.round(Math.abs(diff)))} {diff > 0 ? "more" : "less"}</b> than usual{current && !c.regular ? " by now" : ""}
            </>
          ) : "About the same as usual"}
        </p>
      </div>
      <div className="text-right shrink-0">
        <p className="text-[15px] font-bold tabular-nums">{naira(c.spent)}</p>
        {current && c.forecast !== null && Math.round(c.forecast) > Math.round(c.spent) && (
          <p className="text-xs text-muted tabular-nums">{waiting ? "usually" : "heading for"} {naira(Math.round(c.forecast))}</p>
        )}
      </div>
    </li>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="min-w-0">
      <h2 className="text-lg font-bold px-1 mb-2.5">{title}</h2>
      {children}
    </section>
  );
}

export default function InsightsPage() {
  const router = useRouter();
  const [month, setMonth] = useState(currentMonth());
  const { data, isError, refetch, isPlaceholderData } = useInsights(month);
  const hasAny = !!data && data.trend.some((t) => t.income > 0 || t.spent > 0);
  // A one-off from an earlier month with nothing due now isn't worth a row
  const categories = data?.categories.filter((c) => c.spent > 0 || (c.forecast ?? 0) > 0) ?? [];
  const hasPace = !!data && (data.spent > 0 || data.previous.spent > 0);

  return (
    <>
      <PageHeader title="Insights" back="/dashboard" />
      <div className="px-4 pb-4 flex flex-col gap-4">
        <div className="lg:w-72"><MonthSwitcher month={month} onChange={setMonth} /></div>

        {isError ? (
          <ErrorState onRetry={() => refetch()} />
        ) : !data ? (
          <div className="grid gap-6 lg:grid-cols-2">
            <Skeleton className="h-44 rounded-[24px]" />
            <Skeleton className="h-64 rounded-[20px]" />
          </div>
        ) : !hasAny ? (
          <div className="card">
            <EmptyState
              icon="insights"
              title={month === currentMonth() ? "Nothing to work with yet" : `Nothing logged around ${monthLabel(month)}`}
              description={month === currentMonth() ? "Log a few transactions and you'll see where your month is heading." : "Pick a month you were using Finora."}
              action={month === currentMonth()
                ? { label: "Add transaction", onClick: () => router.push("/transactions/new") }
                : { label: "Back to this month", onClick: () => setMonth(currentMonth()) }}
            />
          </div>
        ) : (
          <div className={`grid gap-6 lg:grid-cols-2 lg:items-start transition-opacity ${isPlaceholderData ? "opacity-60" : ""}`}>
            <div className="flex flex-col gap-6 min-w-0">
              <div className="flex flex-col gap-3">
                <Hero data={data} />
                {data.safe_to_spend && <SafeCard safe={data.safe_to_spend} />}
                <Stats data={data} />
              </div>
              {categories.length > 0 && (
                <Section title="Compared with your usual">
                  <ul className="card divide-y divide-line overflow-hidden">
                    {categories.map((c) => <CategoryRow key={c.name} c={c} current={data.is_current} />)}
                  </ul>
                </Section>
              )}
            </div>
            <div className="flex flex-col gap-6 min-w-0">
              {hasPace && (
                <Section title="Spending day by day">
                  <div className="card p-4">
                    <PaceChart
                      daily={data.daily}
                      names={{ current: name(data.month), previous: name(shiftMonth(data.month, -1)) }}
                      forecast={data.forecast?.total ?? null}
                      days={daysIn(data.month)}
                    />
                  </div>
                </Section>
              )}
              <Section title="Month by month">
                <div className="card p-4"><TrendChart data={data.trend} month={data.month} onPick={setMonth} /></div>
              </Section>
              {data.upcoming.length > 0 && (
                <Section title="Bills coming up"><UpcomingList items={data.upcoming} /></Section>
              )}
            </div>
          </div>
        )}
      </div>
    </>
  );
}
