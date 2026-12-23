from datetime import date
from app.core import agent
from app.core.insights import pay_cycle
from app.db.session import async_session_maker
from app.models.assistant import MoneyItem
from app.models.user import User
from sqlalchemy import select

API = "/api/v1"


async def _add(client, day, amount, category="Food & Groceries", type="expense", notes=None):
    res = await client.post(f"{API}/transactions/", json={
        "amount": amount, "type": type, "category": category, "date": f"{day}T12:00:00", "notes": notes})
    assert res.status_code == 200, res.text


async def _insights(client, **params):
    res = await client.get(f"{API}/insights/", params=params)
    assert res.status_code == 200, res.text
    return res.json()


async def test_forecast_uses_what_usually_comes_later(auth_client):
    # Rent early in the month must not be multiplied out; food late in the month must be expected
    for month in ("2026-09", "2026-10"):
        await _add(auth_client, f"{month}-02", 100000, "Rent & Housing")
        await _add(auth_client, f"{month}-20", 30000 if month == "2026-09" else 50000)
    await _add(auth_client, "2026-11-01", 400000, "Salary", "income")
    await _add(auth_client, "2026-11-02", 100000, "Rent & Housing")
    await _add(auth_client, "2026-11-05", 5000)
    await _add(auth_client, "2026-11-06", 70000, "Transfer")  # own accounts: never counted

    data = await _insights(auth_client, today="2026-11-10")
    assert data["month"] == "2026-11" and data["is_current"] is True
    assert (data["income"], data["spent"]) == (400000, 105000)
    assert data["forecast"] == {"total": 140000, "basis": "history", "months": 2}
    assert data["previous"] == {"spent_by_now": 100000, "spent": 150000, "complete": True}
    safe = data["safe_to_spend"]
    assert (safe["since"], safe["until"], safe["days_left"]) == ("2026-11-01", "2026-12-01", 21)
    assert (safe["left"], safe["per_day"], safe["set_aside"]) == (295000, round(295000 / 21, 2), [])
    food = next(c for c in data["categories"] if c["name"] == "Food & Groceries")
    assert food == {"name": "Food & Groceries", "spent": 5000, "usual_by_now": 0, "usual_month": 40000, "forecast": 40000,
                    "regular": False}
    assert [t["month"] for t in data["trend"]] == ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
    assert data["trend"][-2] == {"month": "2026-10", "income": 0, "spent": 150000}
    assert data["daily"][9] == {"day": 10, "spent": 105000, "previous": 100000}
    assert data["daily"][10]["spent"] is None and data["daily"][30] == {"day": 31, "spent": None, "previous": 150000}


async def test_insights_without_history_and_for_past_months(auth_client):
    empty = await _insights(auth_client, today="2026-11-10")
    assert empty["forecast"] is None and empty["safe_to_spend"] == {"status": "no_pay"} and empty["categories"] == []

    for day in ("01", "02", "03"):
        await _add(auth_client, f"2026-11-{day}", 5000)
    await _add(auth_client, "2026-11-03", 100000, "Rent & Housing")
    assert (await _insights(auth_client, today="2026-11-05"))["forecast"] is None  # too early to guess
    # Food carries on at the same pace; one rent payment doesn't
    assert (await _insights(auth_client, today="2026-11-10"))["forecast"] == {"total": 145000, "basis": "pace", "months": 0}

    past = await _insights(auth_client, month="2026-11", today="2026-12-05")
    assert past["is_current"] is False
    assert past["forecast"] is None and past["safe_to_spend"] is None and past["upcoming"] == []
    # January looks back into the previous year
    assert (await _insights(auth_client, today="2027-01-10"))["trend"][0]["month"] == "2026-08"

    for month in ("nope", "0001-01", "9999-12"):
        assert (await auth_client.get(f"{API}/insights/", params={"month": month})).status_code == 422


async def test_safe_to_spend_sets_bills_aside(auth_client):
    await _add(auth_client, "2026-11-01", 100000, "Salary", "income")
    async with async_session_maker() as db:
        user = (await db.execute(select(User))).scalar_one()
        for email_id, (merchant, amount, currency, due) in enumerate((
            ("EKEDC", 20000, "NGN", date(2026, 11, 28)),
            ("OpenAI", 20, "USD", date(2026, 11, 29)),   # no exchange rate: listed, not subtracted
            ("MTN", 7000, "NGN", date(2026, 12, 2)),     # next month's money
        ), start=1):
            db.add(MoneyItem(user_id=user.id, email_id=email_id, kind="bill", status="open", merchant=merchant,
                             amount=amount, currency=currency, due_on=due))
        await db.commit()
    data = await _insights(auth_client, today="2026-11-27")
    assert [u["merchant"] for u in data["upcoming"]] == ["EKEDC", "OpenAI", "MTN"]
    safe = data["safe_to_spend"]
    assert safe["set_aside"] == [{"name": "Electricity", "amount": 20000}] and safe["not_counted"] == 1
    assert (safe["left"], safe["days_left"], safe["per_day"]) == (80000, 4, 20000)
    electricity = next(c for c in data["categories"] if c["name"] == "Electricity")
    assert electricity["spent"] == 0


RENT = "Rent & Housing"


async def _months(client, day, amount, category, months=("09", "10", "11")):
    for m in months:
        await _add(client, f"2026-{m}-{day}", amount, category, "income" if category == "Salary" else "expense")


async def _forecast(client, today, category):
    data = await _insights(client, today=today)
    return next(c["forecast"] for c in data["categories"] if c["name"] == category)


async def test_safe_to_spend_runs_from_payday_to_payday(auth_client):
    await _add(auth_client, "2026-09-01", 1000)
    await _months(auth_client, "25", 300000, "Salary")
    await _add(auth_client, "2026-11-28", 50000)
    await _add(auth_client, "2026-12-05", 5000, "Gift", "income")  # a small gift isn't a payday

    safe = (await _insights(auth_client, today="2026-12-10"))["safe_to_spend"]
    assert (safe["since"], safe["until"], safe["days_left"]) == ("2026-11-25", "2026-12-25", 15)
    assert (safe["received"], safe["spent"], safe["per_day"]) == (305000, 50000, 17000)
    # Payday passed with nothing logged: no figure rather than a wrong one
    assert (await _insights(auth_client, today="2026-12-26"))["safe_to_spend"] == {"status": "pay_due", "until": "2026-12-25"}
    assert (await _insights(auth_client, today="2027-02-10"))["safe_to_spend"] == {"status": "no_pay"}
    # Paid early for Christmas: January's salary still comes on the 25th
    await _add(auth_client, "2026-12-18", 300000, "Salary", "income")
    safe = (await _insights(auth_client, today="2026-12-20"))["safe_to_spend"]
    assert (safe["until"], safe["days_left"], safe["left"]) == ("2027-01-25", 36, 300000)


def test_pay_cycle():
    def cycle(today, *days):
        return pay_cycle({date.fromisoformat(d): a for d, a in days}, date.fromisoformat(today))
    assert cycle("2026-12-10") is None
    # The 31st stays month end; February has no 31st
    assert cycle("2027-02-01", ("2026-12-31", 9), ("2027-01-31", 9)) == (date(2027, 1, 31), date(2027, 2, 28))
    assert cycle("2026-12-10", ("2026-11-27", 9), ("2026-12-04", 9)) == (date(2026, 12, 4), date(2026, 12, 11))
    # Paid in two parts, with a small top-up in between paydays
    assert cycle("2026-12-10", ("2026-10-25", 9), ("2026-11-25", 6), ("2026-11-27", 6), ("2026-12-08", 1)) \
        == (date(2026, 11, 25), date(2026, 12, 25))


async def test_regular_costs_are_expected_until_paid(auth_client):
    await _add(auth_client, "2026-09-01", 1000)
    await _months(auth_client, "28", 150000, RENT)
    await _add(auth_client, "2026-12-01", 400000, "Salary", "income")
    # Not paid yet: forecast it and hold it back
    data = await _insights(auth_client, today="2026-12-10")
    assert data["safe_to_spend"]["set_aside"] == [{"name": RENT, "amount": 150000}]
    assert data["safe_to_spend"]["left"] == 250000
    # Late: still to come, even on the last day
    assert await _forecast(auth_client, "2026-12-31", RENT) == 150000
    # Paid earlier than usual: done, not expected again
    await _add(auth_client, "2026-12-05", 150000, RENT)
    data = await _insights(auth_client, today="2026-12-10")
    assert data["safe_to_spend"]["set_aside"] == [] and data["safe_to_spend"]["left"] == 250000
    assert await _forecast(auth_client, "2026-12-10", RENT) == 150000


async def test_rent_due_before_a_payday_in_the_next_month_is_set_aside(auth_client):
    await _add(auth_client, "2026-09-01", 1000)
    await _months(auth_client, "05", 100000, RENT, ("09", "10", "11", "12"))
    await _months(auth_client, "25", 300000, "Salary", ("10", "11", "12"))
    safe = (await _insights(auth_client, today="2026-12-25"))["safe_to_spend"]
    assert (safe["until"], safe["set_aside"], safe["left"]) == ("2027-01-25", [{"name": RENT, "amount": 100000}], 200000)


async def test_one_offs_and_part_months_are_not_usual(auth_client):
    await _add(auth_client, "2026-09-01", 1000)
    await _months(auth_client, "20", 30000, "Food & Groceries")
    await _add(auth_client, "2026-10-20", 1200000, RENT)
    data = await _insights(auth_client, today="2026-12-10")
    assert data["forecast"]["total"] == 30000


async def test_first_part_month_is_not_history(auth_client):
    for day in range(20, 31):
        await _add(auth_client, f"2026-11-{day}", 7000)
    for day in range(1, 20):
        await _add(auth_client, f"2026-12-{day:02d}", 7000)
    data = await _insights(auth_client, today="2026-12-19")
    assert data["forecast"] == {"total": 7000 * 31, "basis": "pace", "months": 0}
    assert data["categories"][0]["usual_by_now"] is None and data["previous"]["complete"] is False


async def test_nothing_more_to_come_on_the_last_day_of_a_short_month(auth_client):
    for day in range(1, 32):
        await _add(auth_client, f"2027-01-{day:02d}", 1000)
    for day in range(1, 29):
        await _add(auth_client, f"2027-02-{day:02d}", 1000)
    assert (await _insights(auth_client, today="2027-02-28"))["forecast"]["total"] == 28000


async def test_known_bills_count_once(auth_client):
    await _add(auth_client, "2026-11-02", 50000)
    await _add(auth_client, "2026-12-01", 500000, "Salary", "income")
    await _add(auth_client, "2026-12-10", 4400, "Subscriptions")
    async with async_session_maker() as db:
        user = (await db.execute(select(User))).scalar_one()
        for email_id, extra in enumerate((
            dict(kind="bill", merchant="Greenfield School", amount=200000, due_on=date(2026, 12, 20)),
            # Renews today and the debit is already in: neither listed nor subtracted again
            dict(kind="receipt", merchant="Netflix", amount=4400, recurring="monthly", paid_on=date(2026, 11, 10)),
            dict(kind="receipt", merchant="Gym", amount=5000, recurring="weekly", paid_on=date(2026, 12, 8)),
        ), start=1):
            db.add(MoneyItem(user_id=user.id, email_id=email_id, status="open", currency="NGN", **extra))
        await db.commit()
    data = await _insights(auth_client, today="2026-12-10")
    assert [u["merchant"] for u in data["upcoming"]] == ["Gym", "Greenfield School"]
    # The gym is due on the 15th, 22nd and 29th
    assert data["safe_to_spend"]["set_aside"] == [{"name": "School Fees", "amount": 200000}, {"name": "Others", "amount": 15000}]
    assert data["forecast"]["total"] == 4400 + 200000 + 15000


async def test_trend_window_stays_put_for_recent_months(auth_client):
    await _add(auth_client, "2026-11-02", 5000)
    current = (await _insights(auth_client, today="2026-12-10"))["trend"]
    assert (await _insights(auth_client, today="2026-12-10", month="2026-07"))["trend"] == current
    older = (await _insights(auth_client, today="2026-12-10", month="2026-06"))["trend"]
    assert older[-1]["month"] == "2026-06"


async def test_search_covers_every_month(auth_client):
    await _add(auth_client, "2026-01-05", 3000, "Transport", notes="Bolt to Ikeja")
    await _add(auth_client, "2026-11-05", 4000, "Transport", notes="Danfo")
    await _add(auth_client, "2026-11-06", 500, "Others", notes="100% cotton")

    async def search(q):
        return [t["amount"] for t in (await auth_client.get(f"{API}/transactions/", params={"q": q})).json()]
    assert await search("bolt") == [3000]
    assert await search("TRANSPORT") == [4000, 3000]
    assert await search("bo\x00lt") == [3000]
    assert await search("%") == [500]  # a literal percent sign, not a wildcard


async def test_goals(auth_client, client):
    assert (await auth_client.post(f"{API}/goals/", json={"name": "  ", "target": 1})).status_code == 422
    assert (await auth_client.post(f"{API}/goals/", json={"name": "x", "target": 0})).status_code == 422
    assert (await auth_client.post(f"{API}/goals/", json={"name": "x", "target": 1.5e308})).status_code == 422
    goal = (await auth_client.post(f"{API}/goals/", json={
        "name": " New   laptop ", "target": 600000, "deadline": "2027-06-30"})).json()
    assert goal["name"] == "New laptop" and goal["saved"] == 0 and goal["entries"] == []

    url = f"{API}/goals/{goal['id']}"
    await auth_client.post(f"{url}/entries", json={"amount": 50000, "date": "2026-11-01"})
    goal = (await auth_client.post(f"{url}/entries", json={"amount": -20000, "date": "2026-11-05"})).json()
    assert goal["saved"] == 30000 and [e["amount"] for e in goal["entries"]] == [-20000, 50000]
    for bad, code in ((-30001, 400), (0, 422), (1.5e308, 422)):
        assert (await auth_client.post(f"{url}/entries", json={"amount": bad, "date": "2026-11-06"})).status_code == code

    # A mistyped entry can be removed, but not money that was taken out again since
    withdrawal, deposit = (e["id"] for e in goal["entries"])
    assert (await auth_client.delete(f"{url}/entries/{deposit}")).status_code == 400
    assert (await auth_client.delete(f"{url}/entries/{withdrawal}")).json()["saved"] == 50000
    assert (await auth_client.delete(f"{url}/entries/{withdrawal}")).status_code == 404
    await auth_client.post(f"{url}/entries", json={"amount": -20000, "date": "2026-11-05"})

    edited = (await auth_client.put(url, json={"name": "Laptop", "target": 500000})).json()
    assert (edited["name"], edited["target"], edited["deadline"], edited["saved"]) == ("Laptop", 500000, None, 30000)

    async with async_session_maker() as db:
        ctx = agent.Ctx(db, (await db.execute(select(User))).scalar_one())
        told = await agent.TOOLS["savings_goals"][1](ctx, {})
        assert told["goals"] == [{"name": "Laptop", "target": 500000, "saved": 30000, "deadline": None}]
        assert "daily" not in await agent.TOOLS["month_outlook"][1](ctx, {})

    # Someone else can't see or touch it
    mine = auth_client.headers["Authorization"]
    other = await client.post(f"{API}/auth/register", json={"name": "Bola", "email": "b@example.com", "password": "secret123"})
    client.headers["Authorization"] = f"Bearer {other.json()['access_token']}"
    assert (await client.get(f"{API}/goals/")).json() == []
    for res in (await client.delete(url), await client.delete(f"{url}/entries/{deposit}"), await client.put(url, json={"name": "Mine", "target": 1}),
                await client.post(f"{url}/entries", json={"amount": 1, "date": "2026-11-06"})):
        assert res.status_code == 404
    client.headers["Authorization"] = mine
    assert (await client.delete(url)).status_code == 200
    assert (await client.get(f"{API}/goals/")).json() == []


async def test_logout_clears_cookies_with_matching_attributes(client, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    cookies = (await client.post(f"{API}/auth/logout")).headers.get_list("set-cookie")
    assert len(cookies) == 2
    assert all("Max-Age=0" in c and "Secure" in c and "samesite=none" in c.lower() for c in cookies)
