import { TRANSFER } from "@/lib/categories";
import { shiftMonth } from "@/lib/format";
import type { Insights, SafeToSpend, Transaction, UpcomingMoney } from "@/lib/types";

const TREND_MONTHS = 6;
const HISTORY_MONTHS = 3;
const FULL_MONTH_BY = 3;
const PACE_MIN_DAYS = 7;
const FEW_PAYMENTS = 3;
const STEADY = 1.25;
const PAY = "Salary";
const SAME_PAY_DAYS = 5;
const PAY_GONE_DAYS = 45;
const UNSORTED = "Others";

const sum = (list: number[]) => list.reduce((s, n) => s + n, 0);
const round2 = (n: number) => Math.round(n * 100) / 100;
const daysIn = (month: string) => new Date(Number(month.slice(0, 4)), Number(month.slice(5, 7)), 0).getDate();
const dayOf = (iso: string) => Number(iso.slice(8, 10));
// Dates are plain "2026-12-25" strings, counted in UTC so clock changes can't shift them
const addDays = (iso: string, n: number) => new Date(Date.parse(iso) + n * 86400000).toISOString().slice(0, 10);
const daysBetween = (from: string, to: string) => Math.round((Date.parse(to) - Date.parse(from)) / 86400000);
const sameDay = (iso: string, months: number) => {
  const month = shiftMonth(iso.slice(0, 7), months);
  return `${month}-${String(Math.min(dayOf(iso), daysIn(month))).padStart(2, "0")}`;
};

function median(values: number[]) {
  const s = [...values].sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}

function typical(values: number[]) {
  if (!values.length) return 0;
  if (values.length === 2 && Math.max(...values) > 3 * Math.min(...values)) return Math.min(...values);
  return median(values);
}

function payCycle(salary: Map<string, number>, today: string): [string, string] | null {
  const past = [...salary.keys()].filter((d) => d <= today).sort();
  if (!past.length) return null;
  const normal = median(past.map((d) => salary.get(d)!));
  const paydays: string[] = [];
  for (const d of past) {
    const before = paydays[paydays.length - 1];
    if (salary.get(d)! >= normal / 2 && !(before && daysBetween(before, d) <= SAME_PAY_DAYS)) paydays.push(d);
  }
  const last = paydays[paydays.length - 1];
  if (daysBetween(last, today) > PAY_GONE_DAYS) return null;
  const recent = [last];
  const gaps: number[] = [];
  for (const d of paydays.slice(0, -1).reverse()) {
    const gap = daysBetween(d, recent[recent.length - 1]);
    if (gap > PAY_GONE_DAYS || recent.length === 3) break;
    recent.push(d);
    gaps.push(gap);
  }
  if (gaps.length && median(gaps) < 20) return [last, addDays(last, Math.floor(median(gaps) + 0.5))];
  return [last, recent.map((d, i) => sameDay(d, i + 1)).sort().reverse()[0]];
}

function stillDue(bills: UpcomingMoney[], paid: [string, number][], until: string): UpcomingMoney[] {
  const unused = [...paid];
  const out: UpcomingMoney[] = [];
  for (const item of bills) {
    let when = item.when;
    while (when <= until) {
      const { amount } = item;
      const debit = item.what === "renewal" && amount !== null && item.currency === "NGN"
        ? unused.findIndex(([d, a]) => d <= when && daysBetween(d, when) <= 3 && Math.abs(a - amount) <= Math.max(1, amount * 0.01))
        : -1;
      if (debit >= 0) unused.splice(debit, 1);
      else out.push({ ...item, when });
      if (item.recurring !== "weekly" || item.what !== "renewal") break;
      when = addDays(when, 7);
    }
  }
  return out.sort((a, b) => a.when.localeCompare(b.when));
}

/**
 * Same sums as backend/app/core/insights.py, where the reasoning is written down; keep the two in step.
 * `bills` should reach at least two months ahead.
 */
export function demoInsights(
  transactions: Transaction[], month: string, today: string, bills: UpcomingMoney[], categoryOf: (text: string) => string | null,
): Insights {
  const thisMonth = today.slice(0, 7);
  const is_current = month === thisMonth;
  const days = daysIn(month);
  const cutoff = is_current ? dayOf(today) : 31;
  const trendEnd = shiftMonth(thisMonth, -TREND_MONTHS) < month && month <= thisMonth ? thisMonth : month;
  const trend = Array.from({ length: TREND_MONTHS }, (_, i) => shiftMonth(trendEnd, i - TREND_MONTHS + 1));

  const mine = transactions.filter((t) => t.category !== TRANSFER)
    .map((t) => ({ on: t.date.slice(0, 10), m: t.date.slice(0, 7), d: dayOf(t.date), c: t.category, amount: t.amount, in: t.type === "income" }));
  const firstEver = mine.map((t) => t.on).sort()[0];
  const start = [trend[0], shiftMonth(month, 1 - TREND_MONTHS)].sort()[0];
  const rows = mine.filter((t) => t.m >= start && t.m <= trendEnd);
  const spending = rows.filter((t) => !t.in);
  const income = (m: string) => sum(rows.filter((t) => t.in && t.m === m).map((t) => t.amount));
  const spent = (m: string, category?: string, after = 0, until = 31, cap = 31) => sum(spending
    .filter((t) => t.m === m && (!category || t.c === category) && Math.min(t.d, cap) > after && Math.min(t.d, cap) <= until)
    .map((t) => t.amount));
  const complete = (m: string) => !!firstEver && firstEver <= `${m}-0${FULL_MONTH_BY}`;

  const history = Array.from({ length: TREND_MONTHS - 1 }, (_, i) => shiftMonth(month, -i - 1))
    .filter((m) => complete(m) && spending.some((t) => t.m === m)).slice(0, HISTORY_MONTHS);
  const usual = (category: string, after = 0, until = 31, cap = days) => typical(history.map((m) => spent(m, category, after, until, cap)));
  const few = (category: string) => history.every((m) => spending.filter((t) => t.m === m && t.c === category).length <= FEW_PAYMENTS);
  const regular = (category: string) => {
    const totals = history.map((m) => spent(m, category));
    return totals.length > 1 && few(category) && Math.max(...totals) > 0 && Math.max(...totals) <= STEADY * Math.min(...totals);
  };

  const monthEnd = `${month}-${days}`;
  let due: UpcomingMoney[] = [];
  let upcoming: UpcomingMoney[] = [];
  let cycle: [string, string] | null = null;
  if (is_current) {
    const salary = new Map<string, number>();
    for (const t of rows) if (t.in && t.c === PAY) salary.set(t.on, (salary.get(t.on) ?? 0) + t.amount);
    cycle = payCycle(salary, today);
    const listedTo = [addDays(today, 7), monthEnd].sort()[1];
    const horizon = cycle && cycle[1] > listedTo ? cycle[1] : listedTo;
    const paid = spending.filter((t) => t.on <= today).map((t): [string, number] => [t.on, t.amount]);
    due = stillDue(bills, paid, horizon);
    upcoming = due.filter((b, i) => b.when <= listedTo && due.findIndex((x) => x.id === b.id) === i);
  }
  const known = (until: string) => {
    const out = new Map<string, number>();
    for (const b of due) {
      if (b.when > until || b.currency !== "NGN" || !b.amount) continue;
      const category = categoryOf(`${b.merchant ?? ""} ${b.items ?? ""}`) ?? UNSORTED;
      out.set(category, (out.get(category) ?? 0) + b.amount);
    }
    return out;
  };
  const billed = known(monthEnd);

  const toCome = (category: string) => {
    const unpaid = Math.max(usual(category) - spent(month, category), 0);
    let expected = unpaid;
    if (!regular(category)) {
      expected = Math.max(usual(category, cutoff) - spent(month, category, cutoff), 0);
      if (few(category)) expected = Math.min(expected, unpaid);
    }
    return Math.max(expected, billed.get(category) ?? 0);
  };

  const names = [...new Set([...spending.filter((t) => t.m === month || history.includes(t.m)).map((t) => t.c), ...billed.keys()])];
  const forecasting = is_current && history.length > 0;
  const categories = names.map((name) => ({
    name,
    spent: round2(spent(month, name)),
    usual_by_now: history.length ? round2(usual(name, 0, regular(name) ? 31 : cutoff)) : null,
    usual_month: history.length ? round2(usual(name)) : null,
    forecast: forecasting ? round2(spent(month, name) + toCome(name)) : null,
    regular: regular(name),
  })).sort((a, b) => b.spent - a.spent || (a.name < b.name ? -1 : 1));

  const totalSpent = spent(month);
  let forecast: Insights["forecast"] = null;
  if (forecasting) {
    forecast = { total: round2(totalSpent + sum(names.map(toCome))), basis: "history", months: history.length };
  } else if (is_current && firstEver) {
    const tracked = daysBetween([`${month}-01`, firstEver].sort()[1], today) + 1;
    const paces = new Map(tracked < PACE_MIN_DAYS ? [] : names
      .filter((c) => spending.filter((t) => t.m === month && t.c === c).length >= FEW_PAYMENTS)
      .map((c): [string, number] => [c, (spent(month, c, 0, cutoff) / tracked) * (days - cutoff)]));
    if (paces.size) {
      const rest = [...new Set([...paces.keys(), ...billed.keys()])].map((c) => Math.max(paces.get(c) ?? 0, billed.get(c) ?? 0));
      forecast = { total: round2(totalSpent + sum(rest)), basis: "pace", months: 0 };
    }
  }

  let safe_to_spend: SafeToSpend | null = null;
  if (is_current) {
    safe_to_spend = { status: "no_pay" };
    if (cycle && cycle[1] <= today) {
      safe_to_spend = { status: "pay_due", until: cycle[1] };
    } else if (cycle) {
      const [payday, nextPay] = cycle;
      const before = addDays(nextPay, -1);
      const held = known(before);
      for (const c of names.filter(regular)) {
        let expected = 0;
        for (let m = month; m <= before.slice(0, 7); m = shiftMonth(m, 1)) {
          const by = m === before.slice(0, 7) ? dayOf(before) : 31;
          expected += Math.max(usual(c, 0, by, daysIn(m)) - (m === month ? spent(month, c) : 0), 0);
        }
        held.set(c, Math.max(held.get(c) ?? 0, expected));
      }
      const received = sum(rows.filter((t) => t.in && t.on >= payday && t.on <= today).map((t) => t.amount));
      const used = sum(spending.filter((t) => t.on >= payday && t.on <= before).map((t) => t.amount));
      const left = received - used - sum([...held.values()]);
      const days_left = daysBetween(today, nextPay);
      safe_to_spend = {
        status: "ok", since: payday, until: nextPay, days_left, received: round2(received), spent: round2(used),
        left: round2(left), per_day: round2(Math.max(left, 0) / days_left),
        set_aside: [...held].filter(([, a]) => round2(a) > 0).sort((a, b) => b[1] - a[1] || (a[0] < b[0] ? -1 : 1))
          .map(([name, amount]) => ({ name, amount: round2(amount) })),
        not_counted: due.filter((b) => b.when <= before && (b.currency !== "NGN" || !b.amount)).length,
      };
    }
  }

  const previous = shiftMonth(month, -1);
  const previousDays = daysIn(previous);
  return {
    month,
    is_current,
    income: round2(income(month)),
    spent: round2(totalSpent),
    previous: {
      spent_by_now: round2(spent(previous, undefined, 0, cutoff, days)), spent: round2(spent(previous)), complete: complete(previous),
    },
    forecast,
    safe_to_spend,
    upcoming,
    trend: trend.map((m) => ({ month: m, income: round2(income(m)), spent: round2(spent(m)) })),
    daily: Array.from({ length: Math.max(days, previousDays) }, (_, i) => i + 1).map((d) => ({
      day: d,
      spent: d <= Math.min(cutoff, days) ? round2(spent(month, undefined, 0, d)) : null,
      previous: d <= previousDays ? round2(spent(previous, undefined, 0, d)) : null,
    })),
    categories,
  };
}
