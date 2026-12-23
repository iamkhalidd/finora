import base64
import json
from datetime import date, datetime, time, timedelta
from sqlalchemy import select
from app.core import agent, tasks
from app.db.session import async_session_maker
from app.integrations import deepseek, google
from app.models.assistant import EmailMessage, Task
from app.models.user import User
from app.tests.test_assistant_mail import _connect, configured, gmail_raw  # noqa: F401


async def test_triage_reads_a_task(monkeypatch):
    replies = iter([
        {"category": "needs_reply", "priority": "high", "needs_reply": True, "summary": "Form",
         "task": {"title": "  Send the signed   form ", "due": "2026-12-09"}},
        {"category": "newsletter", "priority": "low", "needs_reply": False, "summary": "News",
         "task": {"title": "Read this", "due": None}},
        {"category": "fyi", "priority": "normal", "needs_reply": False, "summary": "x", "task": {"due": "soon"}},
    ])

    async def fake_chat(messages, **kw):
        return json.dumps(next(replies))
    monkeypatch.setattr(deepseek, "chat", fake_chat)
    email = {"subject": "s", "from_addr": "a@b.c", "body_excerpt": "b"}
    assert (await deepseek.triage(email, "Ada"))["task"] == {"title": "Send the signed form", "due": "2026-12-09"}
    assert (await deepseek.triage(email, "Ada"))["task"] is None  # newsletters never have tasks
    assert (await deepseek.triage(email, "Ada"))["task"] is None  # no title


async def test_tasks_from_email_reminders_and_briefing(auth_client, configured, monkeypatch):
    # In the future whenever the test runs, so it sorts after today's task
    due = str(tasks.local_today("Africa/Lagos") + timedelta(days=2))
    account_id = await _connect(auth_client, monkeypatch)
    inbox = {
        "m1": gmail_raw("m1", "t1", "Bola HR <hr@work.com>", "Contract", "Please send the signed contract by Wednesday"),
        "m2": gmail_raw("m2", "t2", "Shop <deals@shop.com>", "Sale", "Buy now"),
    }

    async def fake_list(account, query, limit):
        return list(inbox)

    async def fake_get(account, gid):
        return inbox[gid]

    async def fake_triage(email, user_name):
        if email["subject"] == "Contract":
            return {"category": "needs_reply", "priority": "high", "needs_reply": True, "summary": "Contract",
                    "task": {"title": "Send the signed contract", "due": due}}
        return {"category": "newsletter", "priority": "low", "needs_reply": False, "summary": "Sale",
                "task": {"title": "Buy shoes", "due": None}}

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(deepseek, "triage", fake_triage)
    await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")
    await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")

    listed = (await auth_client.get("/api/v1/assistant/tasks")).json()
    assert [(t["title"], t["source"], t["due_on"], t["email_subject"], t["email_from"]) for t in listed] == [
        ("Send the signed contract", "email", due, "Contract", "Bola HR"),
    ]

    today = tasks.local_today("Africa/Lagos")
    res = await auth_client.post("/api/v1/assistant/tasks", json={"title": "Call  mum", "remind_time": "00:00"})
    call = res.json()
    assert call["title"] == "Call mum" and call["remind_at"] == f"{today}T00:00" and call["due_on"] is None
    later = (await auth_client.post("/api/v1/assistant/tasks", json={
        "title": "Gym", "due_on": str(today + timedelta(days=1)), "remind_time": "07:30"})).json()
    assert later["remind_at"] == f"{today + timedelta(days=1)}T07:30"
    bad = await auth_client.post("/api/v1/assistant/tasks", json={"title": "x", "remind_time": "7pm"})
    assert bad.status_code == 422

    # The reminder that is due goes out once
    sent = (await auth_client.post("/api/v1/assistant/tasks/reminders")).json()
    assert [t["title"] for t in sent] == ["Call mum"]
    assert (await auth_client.post("/api/v1/assistant/tasks/reminders")).json() == []

    # Moving the date keeps the reminder's time and arms it again
    moved = (await auth_client.patch(f"/api/v1/assistant/tasks/{later['id']}", json={
        "due_on": str(today + timedelta(days=3))})).json()
    assert moved["remind_at"] == f"{today + timedelta(days=3)}T07:30"
    cleared = (await auth_client.patch(f"/api/v1/assistant/tasks/{later['id']}", json={"remind_time": None})).json()
    assert cleared["remind_at"] is None

    # Ticked tasks sink to the bottom; dismissed ones leave the list
    await auth_client.patch(f"/api/v1/assistant/tasks/{call['id']}", json={"status": "done"})
    await auth_client.patch(f"/api/v1/assistant/tasks/{later['id']}", json={"status": "dismissed"})
    listed = (await auth_client.get("/api/v1/assistant/tasks")).json()
    assert [(t["title"], t["status"]) for t in listed] == [("Send the signed contract", "open"), ("Call mum", "done")]
    assert (await auth_client.patch(f"/api/v1/assistant/tasks/{call['id']}", json={"status": "maybe"})).status_code == 400
    assert (await auth_client.patch("/api/v1/assistant/tasks/9999", json={"status": "done"})).status_code == 400

    # Due today shows in the briefing
    await auth_client.post("/api/v1/assistant/tasks", json={"title": "Renew passport", "due_on": str(today)})

    async def fake_briefing(name, day, emails, follow_ups):
        return "Morning."
    monkeypatch.setattr(deepseek, "briefing", fake_briefing)
    content = (await auth_client.post("/api/v1/assistant/briefing")).json()["content"]
    assert "To do:\n- Renew passport (today)" in content


def test_briefing_lines_order():
    today = date(2026, 12, 7)
    rows = [
        Task(id=1, title="Later", status="open", due_on=date(2026, 12, 20)),
        Task(id=2, title="Soon", status="open", due_on=date(2026, 12, 9)),
        Task(id=3, title="Late", status="open", due_on=date(2026, 12, 4)),
        Task(id=4, title="Ping", status="open", remind_at=tasks.to_utc(today, time(15, 0), "Africa/Lagos")),
        Task(id=5, title="Done", status="done", due_on=today),
    ]
    assert tasks.briefing_lines(rows, today, "Africa/Lagos") == [
        "Late (overdue, was due Fri 04 Dec)", "Ping (today, reminder 15:00)", "Soon (due Wed 09 Dec)",
    ]
    assert tasks.to_utc(today, time(9, 0), "Africa/Lagos") == datetime(2026, 12, 7, 8, 0)


async def test_chat_task_tools(auth_client):
    async with async_session_maker() as db:
        user = (await db.execute(select(User))).scalar_one()
        ctx = agent.Ctx(db, user)
        out = json.loads(await agent._run_tool(ctx, "add_task", json.dumps({
            "title": "Pay school fees", "due_date": "2026-12-10", "remind_time": "09:00",
        })))
        assert out["task"]["remind_at"] == "2026-12-10T09:00" and out["task"]["source"] == "chat"
        task_id = out["task"]["id"]
        assert (await db.get(Task, task_id)).remind_at == datetime(2026, 12, 10, 8, 0)  # stored in UTC

        bad = json.loads(await agent._run_tool(ctx, "add_task", json.dumps({"title": "x", "due_date": "Friday"})))
        assert "Dates must look like" in bad["error"]
        assert json.loads(await agent._run_tool(ctx, "add_task", "{}")) == {"error": "A task needs a title"}

        moved = json.loads(await agent._run_tool(ctx, "update_task", json.dumps({"task_id": task_id, "due_date": "2026-12-12"})))
        assert moved["task"]["remind_at"] == "2026-12-12T09:00"
        done = json.loads(await agent._run_tool(ctx, "update_task", json.dumps({"task_id": task_id, "status": "done"})))
        assert done["task"]["status"] == "done"
        listed = json.loads(await agent._run_tool(ctx, "list_tasks", "{}"))
        assert [t["title"] for t in listed["tasks"]] == ["Pay school fees"]
        missing = json.loads(await agent._run_tool(ctx, "update_task", json.dumps({"task_id": 999})))
        assert missing == {"error": "No such task"}


async def test_follow_up_nudge(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    inbox = {
        "s1": gmail_raw("s1", "t4", "Ada <ada@gmail.com>", "Invoice 12", "Please find the invoice attached",
                        labels=("SENT",), to="client@biz.com", minutes_ago=60 * 24 * 4),
        "m1": gmail_raw("m1", "t1", "Tolu <tolu@example.com>", "Hi", "Hello"),
    }

    async def fake_list(account, query, limit):
        return list(inbox)

    async def fake_get(account, gid):
        return inbox[gid]

    async def fake_triage(email, user_name):
        return {"category": "fyi", "priority": "normal", "needs_reply": False, "summary": "hi", "task": None}

    async def fake_nudge(email, user_name, days):
        assert email["subject"] == "Invoice 12" and days == 4
        return "Hi, just checking you got the invoice?\nAda"

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(deepseek, "triage", fake_triage)
    monkeypatch.setattr(deepseek, "draft_nudge", fake_nudge)
    await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")

    async with async_session_maker() as db:
        sent_id = (await db.execute(select(EmailMessage.id).where(EmailMessage.gmail_id == "s1"))).scalar_one()
        received_id = (await db.execute(select(EmailMessage.id).where(EmailMessage.gmail_id == "m1"))).scalar_one()
    assert (await auth_client.post(f"/api/v1/assistant/follow-ups/{received_id}/nudge")).status_code == 400
    action = (await auth_client.post(f"/api/v1/assistant/follow-ups/{sent_id}/nudge")).json()
    assert action["status"] == "proposed" and action["summary"] == "Follow up with client@biz.com: Invoice 12"
    assert action["payload"]["to"] == "client@biz.com"

    sent = {}

    async def fake_send(account, raw, thread_id):
        sent["raw"] = base64.urlsafe_b64decode(raw).decode()
        return {"id": "n1"}
    monkeypatch.setattr(google, "send_message", fake_send)
    assert (await auth_client.post(f"/api/v1/assistant/actions/{action['id']}/approve")).json()["status"] == "executed"
    assert "To: client@biz.com" in sent["raw"] and "Subject: Re: Invoice 12" in sent["raw"]
