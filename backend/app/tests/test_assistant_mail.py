import base64
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from app.core import mail
from app.core.config import settings
from app.db.session import async_session_maker
from app.integrations import deepseek, google
from app.models.assistant import AssistantSettings, ConnectedAccount, EmailMessage
from app.models.email_import import ImportedTransaction
from app.tests.test_alerts import ACCESS_TEXT, GTBANK_HTML
from app.models.user import User


def b64(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def gmail_raw(gid, thread, sender, subject, body, *, labels=("INBOX",), to="ada@example.com", minutes_ago=30, msgid=None):
    return {
        "id": gid, "threadId": thread, "labelIds": list(labels), "snippet": body[:60],
        "internalDate": str(int((datetime.utcnow() - timedelta(minutes=minutes_ago)).timestamp() * 1000)),
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "From", "value": sender}, {"name": "To", "value": to},
                {"name": "Subject", "value": subject}, {"name": "Message-ID", "value": msgid or f"<{gid}@mail>"},
            ],
            "parts": [{"mimeType": "text/plain", "body": {"data": b64(body)}}],
        },
    }


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "cid.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(settings, "CORS_ORIGINS", "https://app.example")


async def _connect(client, monkeypatch, email="ada@gmail.com") -> int:
    async def fake_exchange(code):
        assert code == "the-code"
        return {"access_token": "at", "refresh_token": "rt", "expires_in": 3600, "email": email,
                "scope": " ".join(google.SCOPES)}
    monkeypatch.setattr(google, "exchange_code", fake_exchange)
    res = await client.get("/api/v1/assistant/google/connect")
    state = parse_qs(urlparse(res.json()["url"]).query)["state"][0]
    res = await client.get("/api/v1/assistant/google/callback", params={"code": "the-code", "state": state})
    assert res.status_code == 303
    assert res.headers["location"] == "https://app.example/assistant?gmail=connected"
    async with async_session_maker() as db:
        return (await db.execute(select(ConnectedAccount.id))).scalar_one()


def test_parse_message_strips_quotes_and_html():
    raw = gmail_raw("m1", "t1", "Tolu Adeyemi <Tolu@Example.com>", "Refund",
                    "Hi Ada,\nDid you get it?\n\nOn Mon, 1 Dec 2026 Ada wrote:\n> old text")
    parsed = google.parse_message(raw)
    assert parsed["from_addr"] == "tolu@example.com"
    assert parsed["from_name"] == "Tolu Adeyemi"
    assert parsed["body_excerpt"] == "Hi Ada,\nDid you get it?"
    assert parsed["message_id_header"] == "<m1@mail>"
    assert not parsed["is_sent"]

    raw["payload"]["parts"] = [{"mimeType": "text/html", "body": {"data": b64("<p>Hello <b>there</b></p><script>x()</script>")}}]
    assert google.parse_message(raw)["body_excerpt"] == "Hello there"


def test_exclusion_rules():
    prefs = AssistantSettings(excluded_senders=["doctor@clinic.com", "mybank.com"], excluded_labels=["Label_9"])
    assert mail.is_excluded({"from_addr": "doctor@clinic.com", "labels": []}, prefs)
    assert mail.is_excluded({"from_addr": "alerts@mybank.com", "labels": []}, prefs)
    assert mail.is_excluded({"from_addr": "x@mail.mybank.com", "labels": []}, prefs)
    assert mail.is_excluded({"from_addr": "x@other.com", "labels": ["LABEL_9"]}, prefs)
    assert not mail.is_excluded({"from_addr": "x@notmybank.com", "labels": []}, prefs)


def test_state_is_signed():
    state = google.make_state(7)
    assert google.read_state(state) == 7
    assert google.read_state(state[:-2] + "xx") is None
    assert google.read_state("") is None


async def test_connect_needs_server_setup(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    res = await auth_client.get("/api/v1/assistant/google/connect")
    assert res.status_code == 503


async def test_callback_rejects_bad_state(client, configured):
    res = await client.get("/api/v1/assistant/google/callback", params={"code": "x", "state": "forged"})
    assert res.status_code == 303
    assert res.headers["location"].endswith("gmail=error")


async def test_connect_stores_encrypted_tokens(auth_client, configured, monkeypatch):
    await _connect(auth_client, monkeypatch)
    async with async_session_maker() as db:
        account = (await db.execute(select(ConnectedAccount))).scalar_one()
        assert account.account_email == "ada@gmail.com"
        assert account.refresh_token_enc and "rt" != account.refresh_token_enc
        assert await google.access_token(account) == "at"
    res = await auth_client.get("/api/v1/assistant/accounts")
    assert "token" not in res.text


async def test_sync_triage_draft_and_send(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    inbox = {
        "m1": gmail_raw("m1", "t1", "Tolu <tolu@example.com>", "Concert refund", "Did the refund arrive?"),
        "m2": gmail_raw("m2", "t2", "News <news@paper.com>", "Daily digest", "Top stories"),
        "m3": gmail_raw("m3", "t3", "Doc <doctor@clinic.com>", "Results", "Private"),
        "s1": gmail_raw("s1", "t4", "Ada <ada@gmail.com>", "Invoice", "Please pay", labels=("SENT",),
                        to="client@biz.com", minutes_ago=60 * 24 * 3),
    }

    async def fake_list(account, query, limit):
        return list(inbox)

    async def fake_get(account, gid):
        return inbox[gid]

    async def fake_triage(email, user_name):
        urgent = "refund" in (email["subject"] or "").lower()
        return {"category": "needs_reply" if urgent else "newsletter", "priority": "high" if urgent else "low",
                "needs_reply": urgent, "summary": f"About {email['subject']}"}

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(deepseek, "triage", fake_triage)
    await auth_client.put("/api/v1/assistant/settings", json={"excluded_senders": ["clinic.com"]})

    res = await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")
    assert res.json() == {"queued": False, "new": 3, "triaged": 2, "transactions": 0, "receipts_matched": 0, "error": None}
    # A second sync finds nothing new
    assert (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()["new"] == 0

    needs = (await auth_client.get("/api/v1/assistant/inbox")).json()
    assert [e["subject"] for e in needs] == ["Concert refund"]
    every = (await auth_client.get("/api/v1/assistant/inbox", params={"view": "all"})).json()
    assert {e["subject"] for e in every} == {"Concert refund", "Daily digest"}  # clinic excluded, sent hidden

    follow = (await auth_client.get("/api/v1/assistant/follow-ups")).json()
    assert [(f["to"], f["subject"], f["days"]) for f in follow] == [("client@biz.com", "Invoice", 3)]

    async def fake_draft(email, thread, user_name, instructions):
        assert instructions == "say yes"
        return "Yes, it arrived. Thanks!\nAda"
    monkeypatch.setattr(deepseek, "draft_reply", fake_draft)
    email_id = needs[0]["id"]
    action = (await auth_client.post(f"/api/v1/assistant/inbox/{email_id}/draft", json={"instructions": "say yes"})).json()
    assert action["status"] == "proposed" and action["kind"] == "email.send"
    assert action["payload"]["to"] == "tolu@example.com"

    res = await auth_client.patch(f"/api/v1/assistant/actions/{action['id']}", json={"body": "Got it, thank you!"})
    assert res.json()["payload"]["body"] == "Got it, thank you!"

    sent = {}

    async def fake_send(account, raw, thread_id):
        sent["raw"] = base64.urlsafe_b64decode(raw).decode()
        sent["thread"] = thread_id
        return {"id": "new-msg"}
    monkeypatch.setattr(google, "send_message", fake_send)
    res = await auth_client.post(f"/api/v1/assistant/actions/{action['id']}/approve")
    assert res.json()["status"] == "executed", res.json()
    assert sent["thread"] == "t1"
    assert "To: tolu@example.com" in sent["raw"]
    assert "Subject: Re: Concert refund" in sent["raw"]
    assert "In-Reply-To: <m1@mail>" in sent["raw"]
    assert "Got it, thank you!" in sent["raw"]
    assert (await auth_client.get("/api/v1/assistant/inbox")).json() == []  # handled
    # Sent mail can't be edited any more
    assert (await auth_client.patch(f"/api/v1/assistant/actions/{action['id']}", json={"body": "x"})).status_code == 400


async def test_send_refuses_recipients_outside_thread(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    async with async_session_maker() as db:
        user_id = (await db.execute(select(User.id))).scalar_one()
        db.add(EmailMessage(user_id=user_id, account_id=account_id, gmail_id="m1", thread_id="t1",
                            from_addr="tolu@example.com", to_addrs=["ada@gmail.com"], labels=[],
                            received_at=datetime.utcnow(), needs_reply=True))
        await db.commit()
        email_id = (await db.execute(select(EmailMessage.id))).scalar_one()

    async def fake_draft(*a):
        return "Sure"
    monkeypatch.setattr(deepseek, "draft_reply", fake_draft)
    action = (await auth_client.post(f"/api/v1/assistant/inbox/{email_id}/draft", json={})).json()

    # Simulate a tampered payload (e.g. a prompt-injected address)
    from app.models.assistant import AssistantAction
    async with async_session_maker() as db:
        row = await db.get(AssistantAction, action["id"])
        row.payload = {**row.payload, "to": "attacker@evil.com"}
        await db.commit()

    async def must_not_send(*a):
        raise AssertionError("sent to a stranger")
    monkeypatch.setattr(google, "send_message", must_not_send)
    res = (await auth_client.post(f"/api/v1/assistant/actions/{action['id']}/approve")).json()
    assert res["status"] == "failed"
    assert "not part of this email thread" in res["error"]


async def test_draft_without_ai(auth_client, configured, monkeypatch):
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "")
    account_id = await _connect(auth_client, monkeypatch)
    async with async_session_maker() as db:
        user_id = (await db.execute(select(User.id))).scalar_one()
        db.add(EmailMessage(user_id=user_id, account_id=account_id, gmail_id="m1", thread_id="t1",
                            from_addr="a@b.com", to_addrs=[], labels=[], received_at=datetime.utcnow()))
        await db.commit()
        email_id = (await db.execute(select(EmailMessage.id))).scalar_one()
    res = await auth_client.post(f"/api/v1/assistant/inbox/{email_id}/draft", json={})
    assert res.status_code == 503


async def test_briefing_now_and_due(auth_client, configured, monkeypatch):
    async def fake_briefing(name, date, emails, follow_ups):
        return f"Good morning {name}: {len(emails)} emails."
    monkeypatch.setattr(deepseek, "briefing", fake_briefing)
    assert (await auth_client.get("/api/v1/assistant/briefing")).json() is None
    res = await auth_client.post("/api/v1/assistant/briefing")
    assert res.json()["content"] == "Good morning Ada: 0 emails."
    assert (await auth_client.get("/api/v1/assistant/briefing")).json()["id"] == res.json()["id"]
    actions = (await auth_client.get("/api/v1/assistant/actions")).json()
    assert actions[0]["summary"].startswith("Briefing:")

    async with async_session_maker() as db:
        prefs = (await db.execute(select(AssistantSettings))).scalar_one()
        now = mail.local_now(prefs)
        # Already has today's briefing
        prefs.briefing_time = (now - timedelta(minutes=10)).strftime("%H:%M")
        if (now - timedelta(minutes=10)).date() == now.date():
            assert not await mail.briefing_due(db, prefs)
        # Not yet time
        later = now + timedelta(hours=1)
        if later.date() == now.date():
            prefs.briefing_time = later.strftime("%H:%M")
            assert not await mail.briefing_due(db, prefs)


async def test_sync_survives_rate_limit_and_pages(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    monkeypatch.setattr(mail, "FETCH_PER_RUN", 3)
    monkeypatch.setattr(mail, "FETCH_PAUSE", 0)
    inbox = {f"m{i}": gmail_raw(f"m{i}", f"t{i}", "X <x@y.com>", f"Mail {i}", "hi") for i in range(5)}
    calls = {"n": 0}

    async def fake_list(account, query, limit):
        return list(inbox)

    async def fake_get(account, gid):
        calls["n"] += 1
        if calls["n"] == 3:
            raise google.RateLimited("slow down")
        return inbox[gid]

    async def fake_triage(email, user_name):
        return {"category": "fyi", "priority": "low", "needs_reply": False, "summary": "s"}

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(deepseek, "triage", fake_triage)

    # Cut short by Gmail: keeps and sorts what it got, no error shown
    assert (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json() == \
        {"queued": False, "new": 2, "triaged": 2, "transactions": 0, "receipts_matched": 0, "error": None}
    # Next runs pick up the rest, a few at a time
    assert (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()["new"] == 3
    assert (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()["new"] == 0
    actions = (await auth_client.get("/api/v1/assistant/actions")).json()
    assert actions[-1]["summary"].startswith("Connected Gmail") and actions[-1]["status"] == "executed"


def test_rate_limit_detection():
    import httpx
    assert google._rate_limited(httpx.Response(429))
    assert google._rate_limited(httpx.Response(403, text='{"error": {"message": "Quota exceeded for quota metric"}}'))
    assert not google._rate_limited(httpx.Response(403, text='{"error": {"message": "Insufficient Permission"}}'))


def html_raw(gid, sender, subject, html, minutes_ago=30):
    raw = gmail_raw(gid, gid, sender, subject, "", minutes_ago=minutes_ago)
    raw["payload"]["parts"] = [{"mimeType": "text/html", "body": {"data": b64(html)}}]
    return raw


async def test_sync_imports_bank_alerts_without_ai(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    inbox = {
        "a1": html_raw("a1", "GeNS <GeNS@gtbank.com>", "GeNS Transaction Alert [Debit: NGN4,500.00]", GTBANK_HTML),
        "a2": gmail_raw("a2", "a2", "Access <alerts@accessbankplc.com>", "Access Bank Transaction Alert", ACCESS_TEXT),
        "a3": gmail_raw("a3", "a3", "GTBank <news@gtbank.com>", "Login notification", "You signed in to GTWorld today."),
        "m1": gmail_raw("m1", "m1", "Tolu <tolu@example.com>", "Lunch?", "Free on Friday?"),
    }
    triaged = []

    async def fake_list(account, query, limit):
        return list(inbox)

    async def fake_get(account, gid):
        return inbox[gid]

    async def fake_triage(email, user_name):
        triaged.append(email["subject"])
        return {"category": "fyi", "priority": "low", "needs_reply": False, "summary": "s"}

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(deepseek, "triage", fake_triage)

    res = (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()
    assert (res["new"], res["transactions"], res["triaged"]) == (4, 2, 2)
    # Alerts never reach the AI; the login email is a bank email but not a transaction
    assert sorted(triaged) == ["Login notification", "Lunch?"]

    # Added to the transactions straight away, nothing left to review
    assert (await auth_client.get("/api/v1/imports/")).json() == []
    txs = (await auth_client.get("/api/v1/transactions/")).json()
    assert {(t["type"], t["amount"], t["category"], t["notes"]) for t in txs} == {
        ("expense", 4500.0, "Transport", "TRF/BOLT TECHNOLOGY/LAGOS"),
        ("income", 350000.0, "Salary", "OCT SALARY - ACME LTD"),
    }
    async with async_session_maker() as db:
        gt = (await db.execute(select(EmailMessage).where(EmailMessage.gmail_id == "a1"))).scalar_one()
        assert gt.category == "bank_alert" and not gt.needs_reply
        assert gt.summary.startswith("Money out: ₦4,500.00")

    # The same alert again (say, a second copy) doesn't make a second transaction
    inbox["a4"] = html_raw("a4", "GeNS <GeNS@gtbank.com>", "GeNS Transaction Alert [Debit: NGN4,500.00]", GTBANK_HTML)
    assert (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()["transactions"] == 0
    assert len((await auth_client.get("/api/v1/transactions/")).json()) == 2


async def test_bank_emails_synced_earlier_are_read_once(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    alert = html_raw("a1", "GeNS <GeNS@gtbank.com>", "GeNS Transaction Alert [Debit: NGN4,500.00]", GTBANK_HTML)
    async with async_session_maker() as db:
        db.add(EmailMessage(user_id=1, account_id=account_id, **google.parse_message(alert)))
        await db.commit()
    gets = []

    async def fake_list(account, query, limit):
        return ["a1"]

    async def fake_get(account, gid):
        gets.append(gid)
        return alert

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(mail, "FETCH_PAUSE", 0)

    assert (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()["transactions"] == 1
    assert (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()["transactions"] == 0
    assert gets == ["a1"]  # fetched once, then marked as checked
    async with async_session_maker() as db:
        assert (await db.execute(select(ImportedTransaction.source))).scalar_one() == "gmail"


async def test_briefing_leaves_out_alerts_and_points_to_review(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    alert = html_raw("a1", "GeNS <GeNS@gtbank.com>", "GeNS Transaction Alert [Debit: NGN4,500.00]", GTBANK_HTML)
    seen = []

    async def fake_list(account, query, limit):
        return ["a1"]

    async def fake_get(account, gid):
        return alert

    async def fake_briefing(name, date, emails, follow_ups):
        seen.extend(e["subject"] for e in emails)
        return "Morning."

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(deepseek, "briefing", fake_briefing)
    await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")
    res = (await auth_client.post("/api/v1/assistant/briefing")).json()
    assert seen == []
    assert res["content"] == "Morning.\n\n1 bank transaction from your email was added to Transactions since yesterday."


async def test_alerts_read_by_the_old_reader_are_read_again(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    alert = html_raw("a1", "GeNS <GeNS@gtbank.com>", "GeNS Transaction Alert [Debit: NGN4,500.00]", GTBANK_HTML)
    async with async_session_maker() as db:
        parsed = google.parse_message(alert)
        parsed["labels"] = [*parsed["labels"], "FINORA_ALERT_CHECKED"]
        db.add(EmailMessage(user_id=1, account_id=account_id, **parsed))
        db.add(ImportedTransaction(user_id=1, status="pending", source="gmail", amount=131.26, type="expense",
                                   dedupe_key="old-wrong", subject="old"))
        db.add(ImportedTransaction(user_id=1, status="dismissed", source="gmail", amount=5.0, type="expense",
                                   dedupe_key="kept", subject="kept"))
        await db.commit()

    async def fake_list(account, query, limit):
        return ["a1"]

    async def fake_get(account, gid):
        return alert

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(mail, "FETCH_PAUSE", 0)
    assert (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()["transactions"] == 1
    async with async_session_maker() as db:
        rows = (await db.execute(select(ImportedTransaction.dedupe_key, ImportedTransaction.description))).all()
    assert {k for k, _ in rows} >= {"kept"} and "old-wrong" not in {k for k, _ in rows}
    assert "TRF/BOLT TECHNOLOGY/LAGOS" in {d for _, d in rows}


async def test_alert_between_own_accounts_is_a_transfer(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    async with async_session_maker() as db:
        (await db.get(User, 1)).name = "Ada Obi"
        await db.commit()
    from app.tests.test_alerts import ALAT_2026
    alert = html_raw("a1", "ALAT <no-reply@alat.ng>", "Your ALAT Account Has Been Debited", ALAT_2026)

    async def fake_list(account, query, limit):
        return ["a1"]

    async def fake_get(account, gid):
        return alert

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")
    txs = (await auth_client.get("/api/v1/transactions/")).json()
    assert [(t["category"], t["amount"]) for t in txs] == [("Transfer", 1000.0)]
