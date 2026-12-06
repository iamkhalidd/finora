"""Money from email: receipts, bills and subscriptions.

Receipt and bill emails (sorted by triage) are read once by DeepSeek into MoneyItem rows.
Receipts are then matched to the bank transaction they belong to, which fills in what the
money was for. Recurring charges are the user's subscriptions; bills and renewals coming up
soon go into the briefing.
"""
import calendar
import logging
from datetime import date, datetime, timedelta
from typing import Optional
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core import alerts
from app.integrations import deepseek
from app.models.assistant import EmailMessage, MoneyItem
from app.models.transaction import Transaction

log = logging.getLogger(__name__)

MONEY_CATEGORIES = ("receipt", "bill")
READ_WINDOW = timedelta(days=30)
READ_PER_RUN = 20
MATCH_WINDOW = timedelta(days=21)   # receipts older than this stop looking for their transaction
FALLBACK = {"Others"}               # categories a matched receipt may replace
PERIOD_DAYS = {"weekly": 7, "monthly": 30, "yearly": 365}
PER_MONTH = {"weekly": 52 / 12, "monthly": 1.0, "yearly": 1 / 12}
WAT = timedelta(hours=1)
SHOWN = ("open", "matched")  # not dismissed, and not a second email about the same payment


def _as_date(value: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _email_day(e: EmailMessage) -> date:
    return (e.received_at + WAT).date()


async def read_one(db: AsyncSession, e: EmailMessage) -> MoneyItem:
    """Read one email into a MoneyItem (kind "none" when it holds no payment)."""
    data = await deepseek.read_money({
        "from_name": e.from_name, "from_addr": e.from_addr, "subject": e.subject,
        "received_at": e.received_at, "body_excerpt": e.body_excerpt, "snippet": e.snippet,
    })
    paid_on = _as_date(data["paid_on"])
    if data["kind"] == "receipt" and paid_on is None:
        paid_on = _email_day(e)
    item = MoneyItem(
        user_id=e.user_id, email_id=e.id, kind=data["kind"], merchant=data["merchant"],
        amount=data["amount"], currency=data["currency"], items=data["items"], paid_on=paid_on,
        due_on=_as_date(data["due_on"]), recurring=data["recurring"], renews_on=_as_date(data["renews_on"]),
        status="open",
    )
    db.add(item)
    return item


async def read_pending(db: AsyncSession, user_id: int) -> int:
    """Read receipt and bill emails that haven't been read yet. Returns how many were read."""
    if not deepseek.llm_configured():
        return 0
    seen = select(MoneyItem.email_id).where(MoneyItem.user_id == user_id)
    emails = (await db.execute(select(EmailMessage).where(and_(
        EmailMessage.user_id == user_id, EmailMessage.is_sent.is_(False),
        EmailMessage.category.in_(MONEY_CATEGORIES),
        EmailMessage.received_at >= datetime.utcnow() - READ_WINDOW,
        EmailMessage.id.not_in(seen),
    )).order_by(EmailMessage.received_at.desc()).limit(READ_PER_RUN))).scalars().all()
    done = 0
    for e in emails:
        try:
            await read_one(db, e)
        except deepseek.LLMError as exc:
            log.warning("couldn't read money from email %s: %s", e.id, exc)
            continue
        done += 1
    await db.flush()
    return done


def _note(item: MoneyItem, old: Optional[str]) -> str:
    what = item.merchant or "Receipt"
    if item.items:
        what = f"{what}: {item.items}"
    if old and old.lower().startswith(what.lower()):
        return old
    return f"{what} · {old}"[:300] if old else what[:300]


async def match_receipts(db: AsyncSession, user_id: int) -> int:
    """Link open receipts (and bills) to the bank transaction with the same amount, a few
    days either side. Fills in the transaction's note, and its category when it was Others."""
    items = (await db.execute(select(MoneyItem).where(and_(
        MoneyItem.user_id == user_id, MoneyItem.status == "open",
        MoneyItem.kind.in_(MONEY_CATEGORIES), MoneyItem.amount.is_not(None),
        MoneyItem.created_at >= datetime.utcnow() - MATCH_WINDOW,
    )))).scalars().all()
    taken = set((await db.execute(select(MoneyItem.transaction_id).where(and_(
        MoneyItem.user_id == user_id, MoneyItem.transaction_id.is_not(None),
    )))).scalars())
    matched = 0
    for item in items:
        if (item.currency or "NGN") != "NGN":
            continue  # bank alerts are in naira; a dollar receipt won't match one amount for amount
        anchor = item.paid_on if item.kind == "receipt" else item.due_on
        if anchor is None:
            continue
        before, after = (3, 4) if item.kind == "receipt" else (14, 4)
        start = datetime.combine(anchor - timedelta(days=before), datetime.min.time())
        end = datetime.combine(anchor + timedelta(days=after), datetime.min.time())
        tolerance = max(1.0, item.amount * 0.01)
        candidates = (await db.execute(select(Transaction).where(and_(
            Transaction.user_id == user_id, Transaction.type == "expense",
            Transaction.date >= start, Transaction.date < end,
            Transaction.amount >= item.amount - tolerance, Transaction.amount <= item.amount + tolerance,
        )))).scalars().all()
        candidates = [t for t in candidates if t.id not in taken]
        if not candidates:
            continue
        mid = datetime.combine(anchor, datetime.min.time()) + timedelta(hours=12)
        tx = min(candidates, key=lambda t: (abs(t.amount - item.amount), abs((t.date - mid).total_seconds())))
        tx.notes = _note(item, tx.notes)
        if tx.category in FALLBACK:
            guess = alerts.keyword_category("expense", f"{item.merchant or ''} {item.items or ''}")
            if guess:
                tx.category = guess
        item.transaction_id, item.status = tx.id, "matched"
        taken.add(tx.id)
        matched += 1
    await db.flush()
    return matched


def _same_payment(a: MoneyItem, b: MoneyItem) -> bool:
    """Two emails about one payment (a receipt and a "subscription confirmed", say):
    same kind, merchant, amount and currency on the same day."""
    return (
        a.kind == b.kind and bool(_key(a)) and _key(a) == _key(b)
        and a.amount is not None and b.amount is not None and abs(a.amount - b.amount) < 0.01
        and (a.currency or "NGN") == (b.currency or "NGN")
        and (a.paid_on or a.due_on) is not None and (a.paid_on or a.due_on) == (b.paid_on or b.due_on)
    )


async def mark_duplicates(db: AsyncSession, user_id: int) -> int:
    """Keep one item per payment. The matched one (else the first read) stays; the others
    are marked "duplicate" and hand over what they know about renewals."""
    rows = (await db.execute(select(MoneyItem).where(and_(
        MoneyItem.user_id == user_id, MoneyItem.status.in_(SHOWN), MoneyItem.kind.in_(MONEY_CATEGORIES),
    )))).scalars().all()
    rows = sorted(rows, key=lambda r: (r.status != "matched", r.id))
    kept: list[MoneyItem] = []
    marked = 0
    for row in rows:
        keeper = next((k for k in kept if _same_payment(k, row)), None)
        if keeper is None:
            kept.append(row)
            continue
        keeper.recurring = keeper.recurring or row.recurring
        keeper.renews_on = keeper.renews_on or row.renews_on
        keeper.items = keeper.items or row.items
        row.status = "duplicate"
        marked += 1
    await db.flush()
    return marked


async def process(db: AsyncSession, user_id: int) -> dict:
    """Run after each sync: read new receipts and bills, then match them."""
    read = await read_pending(db, user_id)
    await mark_duplicates(db, user_id)
    matched = await match_receipts(db, user_id)
    return {"read": read, "matched": matched}


# --- What the user sees --------------------------------------------------------

def next_charge(item: MoneyItem, today: date) -> Optional[date]:
    """The next time a recurring charge is due, on or after today."""
    if not item.recurring:
        return None
    step = PERIOD_DAYS[item.recurring]
    nxt = item.renews_on or ((item.paid_on + timedelta(days=step)) if item.paid_on else None)
    if nxt is None:
        return None
    day = nxt.day
    while nxt < today:
        if item.recurring == "monthly":
            # step from the original date so the 31st stays the 31st (or the month's last day)
            total = nxt.month  # next month, counted from 0
            year, month = nxt.year + total // 12, total % 12 + 1
            nxt = date(year, month, min(day, calendar.monthrange(year, month)[1]))
        else:
            nxt += timedelta(days=step)
    return nxt


def item_dict(item: MoneyItem) -> dict:
    return {
        "id": item.id, "kind": item.kind, "merchant": item.merchant, "amount": item.amount,
        "currency": item.currency or "NGN", "items": item.items, "paid_on": item.paid_on,
        "due_on": item.due_on, "recurring": item.recurring, "transaction_id": item.transaction_id,
        "status": item.status, "email_id": item.email_id,
    }


def _key(item: MoneyItem) -> str:
    return (item.merchant or "").strip().lower()


async def subscriptions(db: AsyncSession, user_id: int, today: date) -> list[dict]:
    rows = (await db.execute(select(MoneyItem).where(and_(
        MoneyItem.user_id == user_id, MoneyItem.recurring.is_not(None),
        MoneyItem.kind.in_(MONEY_CATEGORIES), MoneyItem.status.in_(SHOWN),
    )).order_by(MoneyItem.created_at))).scalars().all()
    latest: dict[str, MoneyItem] = {}
    for row in rows:
        latest[_key(row)] = row  # the newest email about each merchant wins
    out = []
    for row in latest.values():
        out.append({**item_dict(row), "next_charge": next_charge(row, today),
                    "per_month": round((row.amount or 0) * PER_MONTH[row.recurring], 2)})
    return sorted(out, key=lambda s: (s["next_charge"] or date.max))


async def upcoming(db: AsyncSession, user_id: int, today: date, days: int = 7) -> list[dict]:
    """Bills due and subscriptions renewing in the next few days (and bills just overdue)."""
    horizon = today + timedelta(days=days)
    bills = (await db.execute(select(MoneyItem).where(and_(
        MoneyItem.user_id == user_id, MoneyItem.kind == "bill", MoneyItem.status == "open",
        MoneyItem.recurring.is_(None), MoneyItem.due_on.is_not(None),
        MoneyItem.due_on >= today - timedelta(days=7), MoneyItem.due_on <= horizon,
    )))).scalars().all()
    out = [{**item_dict(b), "when": b.due_on, "what": "bill"} for b in bills]
    for sub in await subscriptions(db, user_id, today):
        if sub["next_charge"] and sub["next_charge"] <= horizon:
            out.append({**sub, "when": sub["next_charge"], "what": "renewal"})
    return sorted(out, key=lambda u: u["when"])


async def recent_receipts(db: AsyncSession, user_id: int, limit: int = 10) -> list[dict]:
    rows = (await db.execute(select(MoneyItem).where(and_(
        MoneyItem.user_id == user_id, MoneyItem.kind == "receipt", MoneyItem.status.in_(SHOWN),
    )).order_by(MoneyItem.paid_on.desc().nulls_last(), MoneyItem.id.desc()).limit(limit))).scalars().all()
    return [item_dict(r) for r in rows]


async def overview(db: AsyncSession, user_id: int, today: date) -> dict:
    subs = await subscriptions(db, user_id, today)
    return {
        "upcoming": await upcoming(db, user_id, today),
        "subscriptions": subs,
        "monthly_total": round(sum(s["per_month"] for s in subs if s["currency"] == "NGN"), 2),
        "receipts": await recent_receipts(db, user_id),
    }


def _money(amount: Optional[float], currency: str) -> str:
    return f"₦{amount or 0:,.0f}" if currency == "NGN" else f"{currency} {amount or 0:,.2f}"


def _when(day: date, today: date) -> str:
    gap = (day - today).days
    if gap < 0:
        return f"was due {day.strftime('%d %b')}"
    return "today" if gap == 0 else "tomorrow" if gap == 1 else f"on {day.strftime('%a %d %b')}"


def briefing_lines(items: list[dict], today: date, days: int = 3) -> list[str]:
    lines = []
    for u in items:
        if (u["when"] - today).days > days:
            continue
        name = u["merchant"] or "A bill"
        amount = _money(u["amount"], u["currency"])
        if u["what"] == "renewal":
            lines.append(f"{name} renews {_when(u['when'], today)}: {amount}.")
        else:
            lines.append(f"{name} {amount} {'is due ' if u['when'] >= today else ''}{_when(u['when'], today)}.")
    return lines


async def dismiss(db: AsyncSession, user_id: int, item_id: int) -> Optional[MoneyItem]:
    """Hide a bill (paid / not mine) or stop tracking a subscription (all its emails)."""
    item = await db.get(MoneyItem, item_id)
    if item is None or item.user_id != user_id:
        return None
    if item.recurring:
        rows = (await db.execute(select(MoneyItem).where(and_(
            MoneyItem.user_id == user_id, MoneyItem.recurring.is_not(None),
        )))).scalars().all()
        for row in rows:
            if _key(row) == _key(item):
                row.status = "dismissed" if row.status == "open" else row.status
                row.recurring = None
    else:
        item.status = "dismissed"
    await db.flush()
    return item
