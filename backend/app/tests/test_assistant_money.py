from datetime import date, datetime, timedelta
from sqlalchemy import select
from app.core import mail, money
from app.db.session import async_session_maker
from app.integrations import deepseek, google
from app.models.assistant import ConnectedAccount, EmailMessage, MoneyItem
from app.models.transaction import Transaction
from app.models.user import User
from app.tests.test_alerts import GTBANK_HTML
from app.tests.test_assistant_mail import _connect, configured, gmail_raw, html_raw  # noqa: F401

TRIAGE = {"Your Bolt trip": "receipt", "Your receipt from Apple.": "receipt", "DStv bill": "bill", "Lunch?": "fyi"}


async def test_receipts_bills_and_subscriptions_from_email(auth_client, configured, monkeypatch):
    account_id = await _connect(auth_client, monkeypatch)
    inbox = {
        "a1": html_raw("a1", "GeNS <GeNS@gtbank.com>", "GeNS Transaction Alert [Debit: NGN4,500.00]", GTBANK_HTML),
        "r1": gmail_raw("r1", "r1", "Bolt <receipts@bolt.eu>", "Your Bolt trip", "Trip total NGN 4,500"),
        "r2": gmail_raw("r2", "r2", "Apple <no_reply@email.apple.com>", "Your receipt from Apple.", "iCloud+ 1,300"),
        "b1": gmail_raw("b1", "b1", "DStv <bills@dstv.com>", "DStv bill", "Pay 9,000 by tomorrow"),
        "m1": gmail_raw("m1", "m1", "Tolu <tolu@example.com>", "Lunch?", "Free on Friday?"),
    }
    read = []

    async def fake_list(account, query, limit):
        return list(inbox)

    async def fake_get(account, gid):
        return inbox[gid]

    async def fake_triage(email, user_name):
        return {"category": TRIAGE[email["subject"]], "priority": "low", "needs_reply": False, "summary": "s"}

    monkeypatch.setattr(google, "list_message_ids", fake_list)
    monkeypatch.setattr(google, "get_message", fake_get)
    monkeypatch.setattr(deepseek, "triage", fake_triage)
    # The alert's transaction date decides when the Bolt receipt was paid
    await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")
    tx = (await auth_client.get("/api/v1/transactions/")).json()[0]
    alert_day = tx["date"][:10]
    today = date.today()

    async def fake_read(email):
        read.append(email["subject"])
        base = {"merchant": None, "amount": None, "currency": "NGN", "items": None, "paid_on": None,
                "due_on": None, "recurring": None, "renews_on": None}
        if email["subject"] == "Your Bolt trip":
            return {**base, "kind": "receipt", "merchant": "Bolt", "amount": 4500.0, "items": "Trip to Ikeja",
                    "paid_on": alert_day}
        if email["subject"] == "Your receipt from Apple.":
            return {**base, "kind": "receipt", "merchant": "Apple", "amount": 1300.0, "items": "iCloud+ 50 GB",
                    "paid_on": (today - timedelta(days=25)).isoformat(), "recurring": "monthly",
                    "renews_on": (today + timedelta(days=2)).isoformat()}
        return {**base, "kind": "bill", "merchant": "DStv", "amount": 9000.0, "items": "Compact bouquet",
                "due_on": (today + timedelta(days=1)).isoformat()}

    # Emails synced before the reader existed are read on the next sync
    monkeypatch.setattr(deepseek, "read_money", fake_read)
    res = (await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")).json()
    assert res["receipts_matched"] == 1
    assert sorted(read) == ["DStv bill", "Your Bolt trip", "Your receipt from Apple."]

    tx = (await auth_client.get("/api/v1/transactions/")).json()[0]
    assert tx["notes"] == "Bolt: Trip to Ikeja · TRF/BOLT TECHNOLOGY/LAGOS"
    assert tx["category"] == "Transport"  # the user's (or the guessed) category is kept

    overview = (await auth_client.get("/api/v1/assistant/money")).json()
    assert [(u["merchant"], u["what"]) for u in overview["upcoming"]] == [("DStv", "bill"), ("Apple", "renewal")]
    assert [s["merchant"] for s in overview["subscriptions"]] == ["Apple"]
    assert overview["monthly_total"] == 1300
    assert {r["merchant"]: r["transaction_id"] is not None for r in overview["receipts"]} == {"Bolt": True, "Apple": False}

    # Read once only
    await auth_client.post(f"/api/v1/assistant/accounts/{account_id}/sync")
    assert len(read) == 3

    async def fake_briefing(name, day, emails, follow_ups):
        return "Morning."
    monkeypatch.setattr(deepseek, "briefing", fake_briefing)
    content = (await auth_client.post("/api/v1/assistant/briefing")).json()["content"]
    assert "Money coming up:\n- DStv ₦9,000 is due tomorrow.\n- Apple renews on " in content

    # Stop tracking the subscription; the paid bill goes away too
    apple = overview["subscriptions"][0]["id"]
    assert (await auth_client.post(f"/api/v1/assistant/money/{apple}/dismiss")).status_code == 200
    dstv = overview["upcoming"][0]["id"]
    await auth_client.post(f"/api/v1/assistant/money/{dstv}/dismiss")
    overview = (await auth_client.get("/api/v1/assistant/money")).json()
    assert overview["subscriptions"] == [] and overview["upcoming"] == [] and overview["monthly_total"] == 0


async def test_receipt_fills_in_an_others_transaction(auth_client):
    async with async_session_maker() as db:
        user = (await db.execute(select(User))).scalar_one()
        account = ConnectedAccount(user_id=user.id, provider="google", account_email="a@x.com", scopes=[])
        db.add(account)
        await db.flush()
        email = EmailMessage(user_id=user.id, account_id=account.id, gmail_id="g", thread_id="t",
                             received_at=datetime(2026, 12, 2, 10), category="receipt")
        db.add(email)
        older = Transaction(user_id=user.id, amount=2712, type="expense", category="Others",
                            notes="WEB PUR 3PG00001 CHOWDECK", date=datetime(2026, 11, 20, 9))
        right = Transaction(user_id=user.id, amount=2712, type="expense", category="Others",
                            notes="WEB PUR 3PG00001 CHOWDECK", date=datetime(2026, 12, 2, 9))
        db.add_all([older, right])
        await db.flush()
        db.add(MoneyItem(user_id=user.id, email_id=email.id, kind="receipt", merchant="Chowdeck",
                         amount=2712.0, currency="NGN", items="Jollof rice and chicken",
                         paid_on=date(2026, 12, 2), status="open"))
        await db.flush()
        assert await money.match_receipts(db, user.id) == 1
        assert right.notes == "Chowdeck: Jollof rice and chicken · WEB PUR 3PG00001 CHOWDECK"
        assert right.category == "Food & Groceries"
        assert older.category == "Others"
        # Matching again changes nothing
        assert await money.match_receipts(db, user.id) == 0
        await db.commit()


def test_next_charge_rolls_forward():
    item = MoneyItem(recurring="monthly", renews_on=date(2026, 10, 31))
    assert money.next_charge(item, date(2026, 12, 6)) == date(2026, 12, 31)
    item = MoneyItem(recurring="monthly", renews_on=date(2027, 1, 31))
    assert money.next_charge(item, date(2027, 2, 2)) == date(2027, 2, 28)
    assert money.next_charge(MoneyItem(recurring="yearly", paid_on=date(2026, 1, 5)), date(2026, 12, 6)) == date(2027, 1, 5)
    assert money.next_charge(MoneyItem(recurring=None, paid_on=date(2026, 1, 5)), date(2026, 12, 6)) is None


def test_briefing_lines():
    today = date(2026, 12, 6)
    lines = money.briefing_lines([
        {"merchant": "GTBank loan", "amount": 20000, "currency": "NGN", "when": date(2026, 12, 4), "what": "bill"},
        {"merchant": "Netflix", "amount": 4400, "currency": "NGN", "when": today, "what": "renewal"},
        {"merchant": "Spotify", "amount": 5, "currency": "USD", "when": date(2026, 12, 8), "what": "renewal"},
        {"merchant": "Rent", "amount": 1, "currency": "NGN", "when": date(2026, 12, 20), "what": "bill"},
    ], today)
    assert lines == [
        "GTBank loan ₦20,000 was due 04 Dec.",
        "Netflix renews today: ₦4,400.",
        "Spotify renews on Tue 08 Dec: USD 5.00.",
    ]
