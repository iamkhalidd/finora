import base64
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
import pytest
import pywebpush
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select
from app.core import push, tasks
from app.core.config import settings
from app.db.session import async_session_maker
from app.models.assistant import PushSubscription, Task
from app.models.user import User

ROOT = Path(__file__).resolve().parents[2]


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def browser_keys() -> dict:
    """What a real browser hands over: its own P-256 public key and a 16-byte secret."""
    key = ec.generate_private_key(ec.SECP256R1())
    point = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return {"p256dh": b64(point), "auth": b64(os.urandom(16))}


@pytest.fixture
def vapid(monkeypatch):
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "vapid_keys.py")], capture_output=True, text=True, check=True)
    keys = dict(line.split("=", 1) for line in out.stdout.split())
    monkeypatch.setattr(settings, "VAPID_PUBLIC_KEY", keys["VAPID_PUBLIC_KEY"])
    monkeypatch.setattr(settings, "VAPID_PRIVATE_KEY", keys["VAPID_PRIVATE_KEY"])
    monkeypatch.setattr(settings, "VAPID_SUBJECT", "https://finora.example")
    return keys


class FakeResponse:
    def __init__(self, status):
        self.status_code = status
        self.text = ""
        self.headers = {}
        self.reason = ""


async def test_push_off_without_keys(auth_client):
    assert (await auth_client.get("/api/v1/assistant/push")).json() == {"configured": False, "public_key": None, "devices": 0}
    res = await auth_client.post("/api/v1/assistant/push/subscribe", json={
        "endpoint": "https://push.example/abc", "keys": browser_keys()})
    assert res.status_code == 503


async def test_subscribe_send_and_forget_dead_devices(auth_client, vapid, monkeypatch):
    status = (await auth_client.get("/api/v1/assistant/push")).json()
    assert status == {"configured": True, "public_key": vapid["VAPID_PUBLIC_KEY"], "devices": 0}
    bad = await auth_client.post("/api/v1/assistant/push/subscribe", json={"endpoint": "http://x/1", "keys": browser_keys()})
    assert bad.status_code == 400
    for name in ("phone", "laptop"):
        res = await auth_client.post("/api/v1/assistant/push/subscribe", json={
            "endpoint": f"https://fcm.googleapis.com/fcm/send/{name}", "keys": browser_keys()})
    assert res.json()["devices"] == 2

    posted = []

    def fake_post(url, data=None, headers=None, timeout=None, **kw):
        posted.append((url, data, headers))
        return FakeResponse(410 if url.endswith("laptop") else 201)

    # The real encryption and VAPID signing run; only the HTTP call is faked
    monkeypatch.setattr(pywebpush.requests, "post", fake_post)
    assert (await auth_client.post("/api/v1/assistant/push/test")).json() == {"sent": 1}
    phone = next(p for p in posted if p[0].endswith("phone"))
    assert phone[2]["content-encoding"] == "aes128gcm" and phone[2]["ttl"] == str(push.TTL)
    assert phone[2]["authorization"].startswith("vapid t=") and f"k={vapid['VAPID_PUBLIC_KEY']}" in phone[2]["authorization"]
    assert len(phone[1]) > 100 and b"Notifications work" not in phone[1]  # encrypted
    # The laptop's subscription was gone (410) and is forgotten
    assert (await auth_client.get("/api/v1/assistant/push")).json()["devices"] == 1

    await auth_client.post("/api/v1/assistant/push/unsubscribe", json={"endpoint": "https://fcm.googleapis.com/fcm/send/phone"})
    assert (await auth_client.get("/api/v1/assistant/push")).json()["devices"] == 0


async def test_due_reminders_are_pushed_once(auth_client, vapid, monkeypatch):
    sent = []

    def fake_post(sub, payload):
        if sub.endpoint.endswith("broken"):
            raise pywebpush.WebPushException("boom", response=FakeResponse(500))
        sent.append((sub.endpoint, json.loads(payload)))

    monkeypatch.setattr(push, "_post", fake_post)
    now = datetime(2026, 12, 7, 13, 0)
    async with async_session_maker() as db:
        user = (await db.execute(select(User))).scalar_one()
        due = await tasks.add(db, user.id, "Call mum", remind_at=now - timedelta(minutes=1))
        later = await tasks.add(db, user.id, "Gym", remind_at=now + timedelta(hours=1))
        await db.commit()

        # No device yet: the reminder waits for the app
        assert await tasks.push_reminders(db, now) == 0
        assert (await db.get(Task, due.id)).reminded_at is None

        db.add(PushSubscription(user_id=user.id, endpoint="https://push.example/broken", p256dh="k", auth="a"))
        await db.flush()
        # Every device failed: handed back to the app
        assert await tasks.push_reminders(db, now) == 0
        assert (await db.get(Task, due.id)).reminded_at is None

        db.add(PushSubscription(user_id=user.id, endpoint="https://push.example/phone", p256dh="k", auth="a"))
        await db.flush()
        assert await tasks.push_reminders(db, now) == 1
        assert sent == [("https://push.example/phone", {
            "title": "Call mum", "body": "Tap to open your list", "url": "/assistant", "tag": f"task-{due.id}"})]
        assert await tasks.push_reminders(db, now) == 0  # once only
        assert (await db.get(Task, later.id)).reminded_at is None
