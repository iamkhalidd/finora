"""The user's Google Calendar: events, free time, and events the assistant proposes.

Events are read live from Google and never stored. Adding an event is an action that waits
for the user's approval; it only ever goes on the user's own calendar, with no guests, so
nothing is sent to anyone.
"""
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core import actions as action_log
from app.integrations import google
from app.models.assistant import AssistantAction, ConnectedAccount

DAY_START, DAY_END = time(8, 0), time(18, 0)   # free time is looked for in these hours
MIN_FREE = timedelta(minutes=30)


async def calendar_account(db: AsyncSession, user_id: int) -> Optional[ConnectedAccount]:
    """The connected Google account that has calendar access, if any."""
    accounts = (await db.execute(select(ConnectedAccount).where(and_(
        ConnectedAccount.user_id == user_id, ConnectedAccount.provider == "google",
        ConnectedAccount.status == "active",
    )).order_by(ConnectedAccount.id))).scalars().all()
    return next((a for a in accounts if google.has_calendar(a)), None)


def _local(event: dict, tz: ZoneInfo) -> dict:
    """Times in the user's zone. All-day events keep their calendar date."""
    out = dict(event)
    if event["all_day"]:
        out["start"] = event["start"].replace(tzinfo=None)
        out["end"] = event["end"].replace(tzinfo=None) if event["end"] else None
    else:
        out["start"] = event["start"].astimezone(tz).replace(tzinfo=None)
        out["end"] = event["end"].astimezone(tz).replace(tzinfo=None) if event["end"] else None
    return out


async def events(db: AsyncSession, user_id: int, tz_name: str, first: date, last: date) -> list[dict]:
    """Events from the start of `first` to the end of `last`, local time (naive)."""
    account = await calendar_account(db, user_id)
    if account is None:
        raise google.CalendarAccessNeeded("Reconnect Google to let Finora see your calendar")
    tz = ZoneInfo(tz_name)
    start = datetime.combine(first, time.min, tz)
    end = datetime.combine(last + timedelta(days=1), time.min, tz)
    raw = await google.list_events(account, start, end, limit=100)
    return [_local(e, tz) for e in raw if e["response"] != "declined"]


def free_slots(day_events: list[dict], day: date, duration: timedelta = MIN_FREE,
               day_start: time = DAY_START, day_end: time = DAY_END) -> list[tuple[datetime, datetime]]:
    """Gaps of at least `duration` between timed events on `day`, within working hours."""
    cursor = datetime.combine(day, day_start)
    close = datetime.combine(day, day_end)
    busy = sorted(
        (e["start"], e["end"] or e["start"]) for e in day_events
        if not e["all_day"] and e["start"] < close and (e["end"] or e["start"]) > cursor
    )
    gaps = []
    for b_start, b_end in busy:
        if b_start - cursor >= duration:
            gaps.append((cursor, b_start))
        cursor = max(cursor, b_end)
    if close - cursor >= duration:
        gaps.append((cursor, close))
    return gaps


def event_line(e: dict) -> str:
    if e["all_day"]:
        when = "All day"
    else:
        when = f"{e['start']:%H:%M}" + (f"–{e['end']:%H:%M}" if e["end"] else "")
    where = f" ({e['location']})" if e.get("location") else ""
    return f"{when} {e['title']}{where}"


def briefing_lines(day_events: list[dict]) -> list[str]:
    return [event_line(e) for e in day_events]


async def propose_event(
    db: AsyncSession, user_id: int, tz_name: str, title: str, start: datetime, end: Optional[datetime],
    all_day: bool = False, location: Optional[str] = None, notes: Optional[str] = None,
    email_id: Optional[int] = None,
) -> AssistantAction:
    """An event for the user's own calendar, waiting for approval."""
    account = await calendar_account(db, user_id)
    if account is None:
        raise google.CalendarAccessNeeded("Reconnect Google to let Finora see your calendar")
    title = " ".join(title.split())[:200]
    if not title:
        raise ValueError("The event needs a title")
    if all_day:
        start = datetime.combine(start.date(), time.min)
        end = datetime.combine((end or start).date(), time.min)
        if end < start:
            raise ValueError("The event ends before it starts")
    else:
        end = end or start + timedelta(hours=1)
        if end <= start:
            raise ValueError("The event ends before it starts")
    when = f"{start:%a %d %b}" + ("" if all_day else f", {start:%H:%M}–{end:%H:%M}")
    return await action_log.propose(db, user_id, "calendar.create", f"Add to calendar: {title} ({when})", {
        "account_id": account.id, "title": title, "start": start.isoformat(), "end": end.isoformat(),
        "all_day": all_day, "timezone": tz_name, "location": (location or "").strip()[:200] or None,
        "notes": (notes or "").strip()[:1000] or None, "email_id": email_id,
    })


@action_log.executor("calendar.create")
async def _create(db: AsyncSession, action: AssistantAction) -> dict:
    p = action.payload or {}
    account = await db.get(ConnectedAccount, p["account_id"]) if p.get("account_id") else None
    if account is None or account.user_id != action.user_id:
        raise RuntimeError("The Google account for this event is no longer connected")
    start, end = datetime.fromisoformat(p["start"]), datetime.fromisoformat(p["end"])
    if p.get("all_day"):
        # Google's all-day end date is the day after the last day
        span = {"start": {"date": start.date().isoformat()}, "end": {"date": (end.date() + timedelta(days=1)).isoformat()}}
    else:
        tz = p.get("timezone") or "Africa/Lagos"
        span = {"start": {"dateTime": start.isoformat(), "timeZone": tz}, "end": {"dateTime": end.isoformat(), "timeZone": tz}}
    body = {"summary": p["title"], **span}
    if p.get("location"):
        body["location"] = p["location"]
    if p.get("notes"):
        body["description"] = p["notes"]
    created = await google.create_event(account, body)
    return {"event_id": created.get("id"), "link": created.get("htmlLink")}
