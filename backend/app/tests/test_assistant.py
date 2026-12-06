import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from app.core import actions as action_log
from app.core import crypto
from app.core.config import settings
from app.db.session import async_session_maker
from app.models.assistant import AssistantAction
from app.models.user import User


async def _user_id() -> int:
    async with async_session_maker() as db:
        return (await db.execute(select(User.id))).scalar_one()


async def _propose(kind="note", summary="Do a thing", requires_approval=True) -> int:
    async with async_session_maker() as db:
        action = await action_log.propose(db, await _user_id(), kind, summary, {"x": 1}, requires_approval)
        await db.commit()
        return action.id


def test_encryption_round_trip_and_rotation(monkeypatch):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", old)
    assert crypto.encryption_configured()
    token = crypto.encrypt_str("ya29.secret")
    assert "ya29" not in token
    assert crypto.decrypt_str(token) == "ya29.secret"

    # New key first, old key still decrypts
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", f"{new},{old}")
    assert crypto.decrypt_str(token) == "ya29.secret"

    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", new)
    with pytest.raises(ValueError):
        crypto.decrypt_str(token)


def test_encryption_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", "")
    assert not crypto.encryption_configured()
    with pytest.raises(crypto.EncryptionNotConfigured):
        crypto.encrypt_str("x")


async def test_settings_defaults_and_update(auth_client):
    res = await auth_client.get("/api/v1/assistant/settings")
    assert res.status_code == 200
    assert res.json() == {
        "enabled": False, "timezone": "Africa/Lagos", "briefing_time": "06:00",
        "quiet_hours_start": None, "quiet_hours_end": None, "excluded_senders": [], "excluded_labels": [],
    }

    res = await auth_client.put("/api/v1/assistant/settings", json={
        "enabled": True, "briefing_time": "07:30", "quiet_hours_start": "22:00", "quiet_hours_end": "07:00",
        "excluded_senders": [" Doctor@Clinic.com ", "doctor@clinic.com", "", "mybank.com"],
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["enabled"] is True
    assert body["briefing_time"] == "07:30"
    assert body["excluded_senders"] == ["doctor@clinic.com", "mybank.com"]
    assert body["timezone"] == "Africa/Lagos"  # untouched

    assert (await auth_client.get("/api/v1/assistant/settings")).json()["briefing_time"] == "07:30"


@pytest.mark.parametrize("payload", [
    {"timezone": "Mars/Olympus"},
    {"briefing_time": "25:00"},
    {"briefing_time": "6am"},
    {"quiet_hours_start": "9"},
])
async def test_settings_validation(auth_client, payload):
    res = await auth_client.put("/api/v1/assistant/settings", json=payload)
    assert res.status_code == 422


async def test_approve_runs_action_without_queue(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "")
    action_id = await _propose(summary="Summarised 12 emails")

    res = await auth_client.get("/api/v1/assistant/actions", params={"status": "proposed"})
    assert [a["id"] for a in res.json()] == [action_id]

    res = await auth_client.post(f"/api/v1/assistant/actions/{action_id}/approve")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "executed"
    assert body["decided_at"] and body["executed_at"]

    # Can't decide twice
    res = await auth_client.post(f"/api/v1/assistant/actions/{action_id}/reject")
    assert res.status_code == 400


async def test_reject_does_not_run(auth_client):
    action_id = await _propose(kind="email.send", summary="Reply to Tolu")
    res = await auth_client.post(f"/api/v1/assistant/actions/{action_id}/reject")
    assert res.json()["status"] == "rejected"
    assert res.json()["executed_at"] is None


async def test_unknown_kind_fails_safely(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "")
    action_id = await _propose(kind="smart_home.unlock", summary="Unlock the door")
    res = await auth_client.post(f"/api/v1/assistant/actions/{action_id}/approve")
    assert res.json()["status"] == "failed"
    assert "No executor" in res.json()["error"]


async def test_execute_skips_unapproved():
    """The worker must never run something the user hasn't approved."""
    async with async_session_maker() as db:
        db.add(User(name="B", email="b@example.com", hashed_password="x"))
        await db.commit()
    action_id = await _propose()
    async with async_session_maker() as db:
        action = await db.get(AssistantAction, action_id)
        await action_log.execute(db, action)
        assert action.status == "proposed"
        assert action.executed_at is None


async def test_actions_are_private(auth_client, client):
    action_id = await _propose()
    other = await client.post(
        "/api/v1/auth/register", json={"name": "Eve", "email": "eve@example.com", "password": "secret123"},
    )
    headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
    res = await client.post(f"/api/v1/assistant/actions/{action_id}/approve", headers=headers)
    assert res.status_code == 404
    res = await client.get("/api/v1/assistant/actions", headers=headers)
    assert res.json() == []


async def test_status_without_redis(auth_client, monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", "")
    res = await auth_client.get("/api/v1/assistant/status")
    assert res.json() == {
        "queue_configured": False, "worker_last_seen": None, "worker_online": False, "encryption_configured": False,
        "gmail_configured": False, "ai_configured": False,
    }


async def test_accounts_empty(auth_client):
    assert (await auth_client.get("/api/v1/assistant/accounts")).json() == []
    assert (await auth_client.delete("/api/v1/assistant/accounts/99")).status_code == 404
