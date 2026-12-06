import json
from datetime import date, datetime, timedelta, timezone
from sqlalchemy import select
from app.core import agent, schedule
from app.db.session import async_session_maker
from app.integrations import deepseek, google
from app.models.assistant import ConnectedAccount
from app.models.user import User
from app.tests.test_assistant_mail import _connect, configured  # noqa: F401

UTC = timezone.utc


def raw_event(title, start, end=None, *, all_day=False, **extra):
    if all_day:
        span = {"start": {"date": start}, "end": {"date": end}}
    else:
        span = {"start": {"dateTime": start}, "end": {"dateTime": end}}
    return {"id": title.lower().replace(" ", "-"), "summary": title, "status": "confirmed", **span, **extra}


def test_parse_event_and_free_time():
    e = google.parse_event(raw_event(
        "Standup", "2026-12-07T09:00:00+01:00", "2026-12-07T09:30:00+01:00", location="Zoom",
        description="<p>Agenda:<br>numbers</p>", attendees=[{"email": "me@x.com", "self": True, "responseStatus": "accepted"}, {"email": "b@x.com"}],
        hangoutLink="https://meet.google.com/abc",
    ))
    assert (e["title"], e["all_day"], e["location"], e["attendees"], e["response"]) == ("Standup", False, "Zoom", 2, "accepted")
    assert e["start"] == datetime(2026, 12, 7, 8, 0, tzinfo=UTC)
    assert e["description"] == "Agenda: numbers"
    assert google.parse_event(raw_event("Holiday", "2026-12-25", "2026-12-26", all_day=True))["all_day"]

    day = date(2026, 12, 7)
    events = [
        {"title": "Standup", "start": datetime(2026, 12, 7, 9), "end": datetime(2026, 12, 7, 9, 30), "all_day": False},
        {"title": "Lunch", "start": datetime(2026, 12, 7, 12), "end": datetime(2026, 12, 7, 13), "all_day": False},
        {"title": "Long", "start": datetime(2026, 12, 7, 12, 30), "end": datetime(2026, 12, 7, 14), "all_day": False},
        {"title": "Holiday", "start": datetime(2026, 12, 7), "end": datetime(2026, 12, 8), "all_day": True},
        {"title": "Late", "start": datetime(2026, 12, 7, 17, 45), "end": datetime(2026, 12, 7, 19), "all_day": False},
    ]
    gaps = schedule.free_slots(events, day)
    assert [(f"{a:%H:%M}", f"{b:%H:%M}") for a, b in gaps] == [
        ("08:00", "09:00"), ("09:30", "12:00"), ("14:00", "17:45"),
    ]
    assert schedule.free_slots(events, day, timedelta(hours=3)) == [(datetime(2026, 12, 7, 14), datetime(2026, 12, 7, 17, 45))]
    assert schedule.event_line(events[1] | {"location": "Bukka"}) == "12:00–13:00 Lunch (Bukka)"
    assert schedule.event_line(events[3] | {"location": None}) == "All day Holiday"


async def test_calendar_needs_access_then_shows_today(auth_client, configured, monkeypatch):
    assert (await auth_client.get("/api/v1/assistant/calendar")).json()["status"] == "no_account"
    await _connect(auth_client, monkeypatch)
    async with async_session_maker() as db:
        account = (await db.execute(select(ConnectedAccount))).scalar_one()
        account.scopes = [s for s in account.scopes if s != google.CALENDAR_SCOPE]  # connected before calendar
        await db.commit()
    res = (await auth_client.get("/api/v1/assistant/calendar")).json()
    assert res["status"] == "needs_access" and "Reconnect" in res["message"]

    async with async_session_maker() as db:
        account = (await db.execute(select(ConnectedAccount))).scalar_one()
        account.scopes = [*account.scopes, google.CALENDAR_SCOPE]
        await db.commit()
    today = datetime.now(timezone(timedelta(hours=1))).date()
    asked = []

    async def fake_list(account, start, end, limit=50):
        asked.append((start, end))
        tomorrow = today + timedelta(days=1)
        return [google.parse_event(e) for e in (
            raw_event("Standup", f"{today}T09:00:00+01:00", f"{today}T09:30:00+01:00"),
            raw_event("Trip", f"{today}", f"{tomorrow + timedelta(days=1)}", all_day=True),
            raw_event("Dentist", f"{tomorrow}T15:00:00Z", f"{tomorrow}T16:00:00Z"),
            raw_event("Skipped", f"{today}T11:00:00+01:00", f"{today}T12:00:00+01:00",
                      attendees=[{"email": "me@x.com", "self": True, "responseStatus": "declined"}]),
        )]

    monkeypatch.setattr(google, "list_events", fake_list)
    res = (await auth_client.get("/api/v1/assistant/calendar")).json()
    assert res["status"] == "ready"
    # Local (Lagos) days: midnight to midnight, two of them
    assert asked[0][1] - asked[0][0] == timedelta(days=2) and asked[0][0].utcoffset() == timedelta(hours=1)
    first, second = res["days"]
    assert [e["title"] for e in first["events"]] == ["Standup", "Trip"]
    assert [(e["title"], e["start"][11:16]) for e in second["events"]] == [("Trip", "00:00"), ("Dentist", "16:00")]

    async def fake_briefing(name, day, emails, follow_ups):
        return "Morning."
    monkeypatch.setattr(deepseek, "briefing", fake_briefing)
    content = (await auth_client.post("/api/v1/assistant/briefing")).json()["content"]
    assert content.startswith("Morning.\n\nToday's calendar:\n- 09:00–09:30 Standup\n- All day Trip")


async def test_proposed_event_is_added_only_after_approval(auth_client, configured, monkeypatch):
    await _connect(auth_client, monkeypatch)
    created = []

    async def fake_create(account, body):
        created.append(body)
        return {"id": "ev1", "htmlLink": "https://calendar.google.com/ev1"}

    monkeypatch.setattr(google, "create_event", fake_create)
    async with async_session_maker() as db:
        user = (await db.execute(select(User))).scalar_one()
        ctx = agent.Ctx(db, user)
        out = json.loads(await agent._run_tool(ctx, "propose_event", json.dumps({
            "title": "Call with  Tolu", "date": "2026-12-09", "start_time": "14:30", "location": "Phone",
        })))
        assert "NOT in the calendar" in out["status"] and ctx.action_id
        timed = ctx.action_id
        ctx = agent.Ctx(db, user)
        await agent._run_tool(ctx, "propose_event", json.dumps({"title": "Mum's birthday", "date": "2026-12-12"}))
        all_day = ctx.action_id
        bad = json.loads(await agent._run_tool(agent.Ctx(db, user), "propose_event", json.dumps({
            "title": "x", "date": "2026-12-09", "start_time": "15:00", "end_time": "14:00",
        })))
        assert bad == {"error": "The event ends before it starts"}
        await db.commit()
    assert created == []  # nothing is added while it waits

    waiting = (await auth_client.get("/api/v1/assistant/actions", params={"status": "proposed"})).json()
    assert {a["summary"] for a in waiting} == {
        "Add to calendar: Call with Tolu (Wed 09 Dec, 14:30–15:30)", "Add to calendar: Mum's birthday (Sat 12 Dec)",
    }
    res = (await auth_client.post(f"/api/v1/assistant/actions/{timed}/approve")).json()
    assert res["status"] == "executed" and res["result"]["link"] == "https://calendar.google.com/ev1"
    await auth_client.post(f"/api/v1/assistant/actions/{all_day}/approve")
    assert created == [
        {"summary": "Call with Tolu", "location": "Phone",
         "start": {"dateTime": "2026-12-09T14:30:00", "timeZone": "Africa/Lagos"},
         "end": {"dateTime": "2026-12-09T15:30:00", "timeZone": "Africa/Lagos"}},
        {"summary": "Mum's birthday", "start": {"date": "2026-12-12"}, "end": {"date": "2026-12-13"}},
    ]


async def test_calendar_tools_without_access(auth_client):
    async with async_session_maker() as db:
        user = (await db.execute(select(User))).scalar_one()
        out = json.loads(await agent._run_tool(agent.Ctx(db, user), "list_events", "{}"))
    assert out == {"error": "Reconnect Google to let Finora see your calendar"}
