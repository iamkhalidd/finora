"""Tasks and reminders.

A task is something the user has to do. It comes from the user (the Tasks list), from the
chat (add_task), or from an email that asks them to do something (picked up during triage).
Tasks live only in Finora: adding, ticking or dismissing one touches nothing outside, so
they need no approval.

A reminder is a task with remind_at. The app asks for due reminders (claim_reminders)
while it is open, and the morning briefing lists what is due or overdue.
"""
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Optional
from zoneinfo import ZoneInfo
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core import push
from app.integrations.deepseek import TASK_CATEGORIES
from app.models.assistant import EmailMessage, PushSubscription, Task

STATUSES = {"open", "done", "dismissed"}
DONE_SHOWN = timedelta(days=3)    # ticked tasks stay in the list this long
BRIEFING_MAX = 8


def clean_title(value) -> str:
    title = " ".join(str(value or "").split())[:200]
    if not title:
        raise ValueError("A task needs a title")
    return title


def parse_time(value) -> Optional[time]:
    if value in (None, ""):
        return None
    try:
        return datetime.strptime(str(value).strip()[:5], "%H:%M").time()
    except ValueError:
        raise ValueError("Times must look like 14:30")


def parse_day(value) -> Optional[date]:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        raise ValueError(f"Dates must look like 2026-12-31, got {value!r}")


def to_utc(day: date, at: time, tz_name: str) -> datetime:
    """A local date and time as naive UTC, the way the database keeps times."""
    return datetime.combine(day, at, ZoneInfo(tz_name)).astimezone(timezone.utc).replace(tzinfo=None)


def to_local(moment: datetime, tz_name: str) -> datetime:
    return moment.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(tz_name)).replace(tzinfo=None)


def local_today(tz_name: str) -> date:
    return datetime.now(ZoneInfo(tz_name)).date()


def reminder(day: Optional[date], at: Optional[time], tz_name: str) -> Optional[datetime]:
    """When to remind: the time on the due date, or today when there is no date."""
    if at is None:
        return None
    return to_utc(day or local_today(tz_name), at, tz_name)


async def add(
    db: AsyncSession, user_id: int, title, *, due_on: Optional[date] = None, remind_at: Optional[datetime] = None,
    notes: Optional[str] = None, source: str = "user", email_id: Optional[int] = None,
) -> Task:
    task = Task(
        user_id=user_id, title=clean_title(title), notes=(" ".join(str(notes).split())[:500] or None) if notes else None,
        due_on=due_on, remind_at=remind_at, source=source, email_id=email_id,
    )
    db.add(task)
    await db.flush()
    return task


async def from_email(db: AsyncSession, email: EmailMessage, found: Optional[dict]) -> Optional[Task]:
    """The task an email asks for, once per email."""
    if not found or email.is_sent or email.category not in TASK_CATEGORIES:
        return None
    exists = (await db.execute(select(Task.id).where(Task.email_id == email.id))).first()
    if exists:
        return None
    try:
        due = parse_day(found.get("due"))
        return await add(db, email.user_id, found.get("title"), due_on=due, source="email", email_id=email.id)
    except ValueError:
        return None


async def own(db: AsyncSession, user_id: int, task_id) -> Task:
    try:
        task = await db.get(Task, int(task_id))
    except (TypeError, ValueError):
        task = None
    if task is None or task.user_id != user_id:
        raise ValueError("No such task")
    return task


def set_status(task: Task, status: str) -> None:
    if status not in STATUSES:
        raise ValueError("Status must be open, done or dismissed")
    task.status = status
    task.done_at = datetime.utcnow() if status != "open" else None


def _order(t: Task):
    return (t.status != "open", t.due_on is None, t.due_on or date.max, t.remind_at or datetime.max, t.id)


async def listing(db: AsyncSession, user_id: int) -> list[Task]:
    """Open tasks, then the ones ticked in the last few days."""
    rows = (await db.execute(select(Task).where(and_(
        Task.user_id == user_id,
        or_(Task.status == "open", and_(Task.status == "done", Task.done_at >= datetime.utcnow() - DONE_SHOWN)),
    )))).scalars().all()
    return sorted(rows, key=_order)


async def claim_reminders(db: AsyncSession, user_id: int, now: Optional[datetime] = None) -> list[Task]:
    """Reminders that are due and haven't gone out, marked as sent."""
    now = now or datetime.utcnow()
    rows = (await db.execute(select(Task).where(and_(
        Task.user_id == user_id, Task.status == "open",
        Task.remind_at.is_not(None), Task.remind_at <= now, Task.reminded_at.is_(None),
    )).order_by(Task.remind_at))).scalars().all()
    for t in rows:
        t.reminded_at = now
    await db.flush()
    return list(rows)


def task_dict(t: Task, tz_name: str, today: date, email: Optional[EmailMessage] = None) -> dict:
    return {
        "id": t.id, "title": t.title, "notes": t.notes, "due_on": t.due_on,
        # local wall time without a zone, like calendar events
        "remind_at": to_local(t.remind_at, tz_name).isoformat(timespec="minutes") if t.remind_at else None,
        "status": t.status, "source": t.source,
        "overdue": t.status == "open" and t.due_on is not None and t.due_on < today,
        "email_id": t.email_id,
        "email_subject": (email.subject or "(no subject)") if email else None,
        "email_from": (email.from_name or email.from_addr) if email else None,
        "done_at": t.done_at,
    }


async def dicts(db: AsyncSession, tasks: Iterable[Task], tz_name: str) -> list[dict]:
    tasks = list(tasks)
    ids = {t.email_id for t in tasks if t.email_id}
    emails = {}
    if ids:
        emails = {e.id: e for e in (await db.execute(select(EmailMessage).where(EmailMessage.id.in_(ids)))).scalars()}
    today = local_today(tz_name)
    return [task_dict(t, tz_name, today, emails.get(t.email_id)) for t in tasks]


def briefing_lines(tasks: Iterable[Task], today: date, tz_name: str) -> list[str]:
    """Overdue, due today, and today's reminders, most pressing first."""
    lines = []
    for t in tasks:
        if t.status != "open":
            continue
        remind = to_local(t.remind_at, tz_name) if t.remind_at else None
        if t.due_on and t.due_on < today:
            lines.append((0, t.due_on, f"{t.title} (overdue, was due {t.due_on:%a %d %b})"))
        elif t.due_on == today or (remind and remind.date() == today):
            at = f", reminder {remind:%H:%M}" if remind and remind.date() == today else ""
            lines.append((1, today, f"{t.title} (today{at})"))
        elif t.due_on and t.due_on <= today + timedelta(days=2):
            lines.append((2, t.due_on, f"{t.title} (due {t.due_on:%a %d %b})"))
    lines.sort(key=lambda x: (x[0], x[1]))
    return [text for _, _, text in lines[:BRIEFING_MAX]]


async def push_reminders(db: AsyncSession, now: Optional[datetime] = None) -> int:
    """Send due reminders to the devices of users who turned notifications on.

    Users without a device keep theirs for the app to show. When no device takes a
    reminder, it is handed back so the app still shows it next time it is open.
    """
    if not push.configured():
        return 0
    now = now or datetime.utcnow()
    user_ids = list((await db.execute(select(Task.user_id).where(and_(
        Task.status == "open", Task.remind_at.is_not(None), Task.remind_at <= now, Task.reminded_at.is_(None),
        Task.user_id.in_(select(PushSubscription.user_id)),
    )).distinct())).scalars())
    sent = 0
    for user_id in user_ids:
        for task in await claim_reminders(db, user_id, now):
            body = f"Due {task.due_on:%a %d %b}" if task.due_on and task.due_on > now.date() else "Tap to open your list"
            if await push.send(db, user_id, task.title, body, url="/assistant", tag=f"task-{task.id}"):
                sent += 1
            else:
                task.reminded_at = None
    await db.flush()
    return sent
