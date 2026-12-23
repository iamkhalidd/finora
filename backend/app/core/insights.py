"""Where the month is heading, worked out from the user's own past months.

Two kinds of spending behave differently, so they are forecast differently:
- Regular costs (rent, subscriptions, money sent home): much the same amount every month in a
  few payments. What's still to come is whatever hasn't been paid yet, early or late.
- Everything else (food, transport): what's still to come is what the user usually spends
  *after* this day of the month.

"Safe to spend" runs from payday to payday, not to the end of the calendar month: most
salaries land around the 25th and have to last until the next one.
"""
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median
from typing import Optional
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core import alerts, money
from app.models.transaction import TRANSFER, Transaction

TREND_MONTHS = 6
HISTORY_MONTHS = 3      # past months that count as "usual"
FULL_MONTH_BY = 3       # a first month started later than this day is only part of a month
PACE_MIN_DAYS = 7       # with no past months, wait this long before guessing from pace
FEW_PAYMENTS = 3        # up to this many a month is a bill or two, not day-to-day spending
STEADY = 1.25           # regular costs vary by at most this much between months
PAY = "Salary"
SAME_PAY_DAYS = 5       # a salary paid in parts this close together is one payday
PAY_GONE_DAYS = 45      # no salary for this long: don't guess when the next one is
UNSORTED = "Others"     # where the app files a payment it can't place


def _shift(first: date, months: int) -> date:
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _days(first: date) -> int:
    return monthrange(first.year, first.month)[1]


def _same_day(day: date, months: int) -> date:
    first = _shift(day, months)
    return first.replace(day=min(day.day, _days(first)))


def _typical(values: list[float]) -> float:
    """What a normal month looks like. One-offs (a year's rent, a new phone) must not count."""
    if not values:
        return 0.0
    if len(values) == 2 and max(values) > 3 * min(values):
        return min(values)
    return median(values)


def pay_cycle(salary: dict[date, float], today: date) -> Optional[tuple[date, date]]:
    """The latest payday and the next one expected. None when there's no recent salary to go by."""
    past = sorted(d for d in salary if d <= today)
    if not past:
        return None
    normal = median(salary[d] for d in past)
    paydays: list[date] = []
    for day in past:
        if salary[day] >= normal / 2 and not (paydays and (day - paydays[-1]).days <= SAME_PAY_DAYS):
            paydays.append(day)
    last = paydays[-1]
    if (today - last).days > PAY_GONE_DAYS:
        return None
    recent, gaps = [last], []
    for day in reversed(paydays[:-1]):
        gap = (recent[-1] - day).days
        if gap > PAY_GONE_DAYS or len(recent) == 3:
            break
        recent.append(day)
        gaps.append(gap)
    if gaps and median(gaps) < 20:  # weekly or fortnightly
        return last, last + timedelta(days=int(median(gaps) + 0.5))
    # Monthly. The latest of the recent dates, so one early December salary doesn't promise an early January one
    return last, max(_same_day(day, i + 1) for i, day in enumerate(recent))


def _due(upcoming: list[dict], paid: list[tuple[date, float]], until: date) -> list[dict]:
    """Everything still to be paid up to `until`: weekly renewals as often as they fall, and
    without renewals whose debit is already in the transactions."""
    unused, out = list(paid), []
    for item in upcoming:
        when = item["when"]
        while when <= until:
            debit = next((p for p in unused if item["what"] == "renewal" and item["amount"] is not None
                          and item["currency"] == "NGN" and 0 <= (when - p[0]).days <= 3
                          and abs(p[1] - item["amount"]) <= max(1.0, item["amount"] * 0.01)), None)
            if debit:
                unused.remove(debit)
            else:
                out.append({**item, "when": when})
            if item["recurring"] != "weekly" or item["what"] != "renewal":
                break
            when += timedelta(days=7)
    return sorted(out, key=lambda u: u["when"])


async def month_insights(db: AsyncSession, user_id: int, month: date, today: date) -> dict:
    """`month` is the first day of the month to describe; `today` is the user's local date."""
    this_month = today.replace(day=1)
    is_current = month == this_month
    days = _days(month)
    cutoff = today.day if is_current else 31  # compare like with like: the same days of each month
    # The trend stays put while the user looks through recent months
    trend_end = this_month if _shift(this_month, -TREND_MONTHS) < month <= this_month else month
    trend = [_shift(trend_end, -i) for i in range(TREND_MONTHS - 1, -1, -1)]
    start, end = min(trend[0], _shift(month, -TREND_MONTHS + 1)), _shift(trend_end, 1)

    mine = and_(Transaction.user_id == user_id, Transaction.category != TRANSFER)
    first_ever = (await db.execute(select(func.min(Transaction.date)).where(mine))).scalar()
    rows = (await db.execute(
        select(Transaction.date, Transaction.type, Transaction.category, Transaction.amount).where(and_(
            mine, Transaction.date >= datetime(start.year, start.month, 1),
            Transaction.date < datetime(end.year, end.month, 1),
        ))
    )).all()

    income: dict[date, float] = defaultdict(float)
    # month -> category -> [(day, amount)]
    spending: dict[date, dict[str, list[tuple[int, float]]]] = defaultdict(lambda: defaultdict(list))
    for when, kind, category, amount in rows:
        first = date(when.year, when.month, 1)
        if kind == "income":
            income[first] += amount
        else:
            spending[first][category].append((when.day, amount))

    def spent(first: date, category: Optional[str] = None, after: int = 0, until: int = 31, cap: int = 31) -> float:
        """`cap` folds the days past the end of a shorter month into its last day."""
        groups = [spending[first][category]] if category else list(spending[first].values())
        return sum(amount for g in groups for day, amount in g if after < min(day, cap) <= until)

    def complete(first: date) -> bool:
        return first_ever is not None and first_ever.date() <= first + timedelta(days=FULL_MONTH_BY - 1)

    # Part of a first month isn't "usual": it would make ordinary spending look like overspending
    earlier = [_shift(month, -i) for i in range(1, TREND_MONTHS)]
    history = [m for m in earlier if complete(m) and any(spending[m].values())][:HISTORY_MONTHS]

    def usual(category: str, after: int = 0, until: int = 31, cap: int = days) -> float:
        return _typical([spent(m, category, after, until, cap) for m in history])

    def few(category: str) -> bool:
        return all(len(spending[m][category]) <= FEW_PAYMENTS for m in history)

    def regular(category: str) -> bool:
        totals = [spent(m, category) for m in history]
        return len(totals) > 1 and few(category) and 0 < max(totals) <= STEADY * min(totals)

    upcoming, due, safe = [], [], None
    month_end = date(month.year, month.month, days)
    if is_current:
        salary: dict[date, float] = defaultdict(float)
        for when, kind, category, amount in rows:
            if kind == "income" and category == PAY:
                salary[when.date()] += amount
        cycle = pay_cycle(salary, today)
        listed_to = max(today + timedelta(days=7), month_end)
        horizon = max(listed_to, cycle[1]) if cycle else listed_to
        debits = [(when.date(), amount) for when, kind, _, amount in rows if kind != "income" and when.date() <= today]
        due = _due(await money.upcoming(db, user_id, today, (horizon - today).days), debits, horizon)
        shown = set()
        for item in due:
            if item["when"] <= listed_to and item["id"] not in shown:
                shown.add(item["id"])
                upcoming.append(item)

    def known(until: date) -> dict[str, float]:
        """Bills from the user's email, by the category their payment will be filed under."""
        out: dict[str, float] = defaultdict(float)
        for item in due:
            # Only naira amounts can be counted; there is no exchange rate to convert the rest
            if item["when"] <= until and item["currency"] == "NGN" and item["amount"]:
                text = f"{item['merchant'] or ''} {item['items'] or ''}"
                out[alerts.keyword_category("expense", text) or UNSORTED] += item["amount"]
        return out

    bills = known(month_end)

    def to_come(category: str) -> float:
        """Spending not logged yet that should still happen this month."""
        unpaid = max(usual(category) - spent(month, category), 0)
        if regular(category):
            expected = unpaid
        else:
            expected = max(usual(category, after=cutoff) - spent(month, category, after=cutoff), 0)
            if few(category):
                expected = min(expected, unpaid)  # already paid, just earlier than usual
        # A bill in the email is usually one of the payments expected anyway, so don't add the two
        return max(expected, bills.get(category, 0))

    names = {c for m in [month, *history] for c, group in spending[m].items() if group} | set(bills)
    forecasting = is_current and bool(history)
    categories = sorted((
        {
            "name": c,
            "spent": round(spent(month, c), 2),
            # The day a regular cost is paid says nothing, so compare those with the whole month
            "usual_by_now": round(usual(c, until=31 if regular(c) else cutoff), 2) if history else None,
            "usual_month": round(usual(c), 2) if history else None,
            "forecast": round(spent(month, c) + to_come(c), 2) if forecasting else None,
            "regular": regular(c),
        } for c in names
    ), key=lambda c: (-c["spent"], c["name"]))

    total_spent, total_income = spent(month), income[month]
    forecast = None
    if forecasting:
        forecast = {
            "total": round(total_spent + sum(to_come(c) for c in names), 2), "basis": "history", "months": len(history),
        }
    elif is_current and first_ever:
        tracked = (today - max(month, first_ever.date())).days + 1
        # Only day-to-day spending carries on at a pace; one rent payment doesn't
        paces = {c: spent(month, c, until=cutoff) / tracked * (days - cutoff)
                 for c, group in spending[month].items() if len(group) >= FEW_PAYMENTS} if tracked >= PACE_MIN_DAYS else {}
        if paces:
            rest = sum(max(paces.get(c, 0), bills.get(c, 0)) for c in {*paces, *bills})
            forecast = {"total": round(total_spent + rest, 2), "basis": "pace", "months": 0}

    if is_current:
        safe = {"status": "no_pay"}
        if cycle and cycle[1] <= today:
            safe = {"status": "pay_due", "until": cycle[1]}
        elif cycle:
            payday, next_pay = cycle
            before = next_pay - timedelta(days=1)
            held = known(before)
            for c in names:
                if not regular(c):
                    continue
                expected, first = 0.0, month
                while first <= before:
                    # What's normally paid by then; paid late still counts, paid early doesn't
                    by = before.day if first == before.replace(day=1) else 31
                    normal = usual(c, until=by, cap=_days(first))
                    expected += max(normal - (spent(month, c) if first == month else 0), 0)
                    first = _shift(first, 1)
                held[c] = max(held.get(c, 0), expected)
            received = sum(amount for when, kind, _, amount in rows if kind == "income" and payday <= when.date() <= today)
            used = sum(amount for when, kind, _, amount in rows if kind != "income" and payday <= when.date() <= before)
            left = received - used - sum(held.values())
            days_left = (next_pay - today).days
            safe = {
                "status": "ok", "since": payday, "until": next_pay, "days_left": days_left,
                "received": round(received, 2), "spent": round(used, 2),
                "left": round(left, 2), "per_day": round(max(left, 0) / days_left, 2),
                "set_aside": [{"name": c, "amount": round(a, 2)}
                              for c, a in sorted(held.items(), key=lambda h: (-h[1], h[0])) if round(a, 2) > 0],
                # In another currency or without an amount: the user has to allow for these
                "not_counted": sum(1 for u in due if u["when"] <= before and (u["currency"] != "NGN" or not u["amount"])),
            }

    previous = _shift(month, -1)
    running, running_previous, daily = 0.0, 0.0, []
    for day in range(1, max(days, _days(previous)) + 1):
        running += spent(month, after=day - 1, until=day)
        running_previous += spent(previous, after=day - 1, until=day)
        daily.append({
            "day": day,
            "spent": round(running, 2) if day <= min(cutoff, days) else None,
            "previous": round(running_previous, 2) if day <= _days(previous) else None,
        })

    return {
        "month": month.strftime("%Y-%m"),
        "is_current": is_current,
        "income": round(total_income, 2),
        "spent": round(total_spent, 2),
        "previous": {
            "spent_by_now": round(spent(previous, until=cutoff, cap=days), 2),
            "spent": round(spent(previous), 2), "complete": complete(previous),
        },
        "forecast": forecast,
        "safe_to_spend": safe,
        "upcoming": upcoming,
        "trend": [{"month": m.strftime("%Y-%m"), "income": round(income[m], 2), "spent": round(spent(m), 2)} for m in trend],
        "daily": daily,
        "categories": categories,
    }
