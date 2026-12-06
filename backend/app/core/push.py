"""Web push: notifications that reach a phone or computer while Finora is closed.

A browser that agrees to notifications gives us a subscription (an endpoint at its push
service plus two keys). We encrypt a short message for it and sign the request with our
VAPID key; the browser's service worker (frontend public/sw.js) shows it.
"""
import asyncio
import json
import logging
from datetime import datetime
from typing import Optional
from urllib.parse import urlparse
from pywebpush import WebPushException, webpush
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.models.assistant import PushSubscription

log = logging.getLogger(__name__)

GONE = {404, 410}   # the browser dropped the subscription
TTL = 6 * 3600      # push services keep an undelivered message this long (phone off, no signal)


def configured() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def _subject() -> str:
    return settings.VAPID_SUBJECT or settings.frontend_url


async def subscribe(db: AsyncSession, user_id: int, endpoint: str, p256dh: str, auth: str,
                    user_agent: Optional[str] = None) -> PushSubscription:
    if urlparse(endpoint).scheme != "https":
        raise ValueError("Not a push endpoint")
    row = (await db.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint))).scalar_one_or_none()
    if row is None:
        row = PushSubscription(endpoint=endpoint, user_id=user_id, p256dh=p256dh, auth=auth)
        db.add(row)
    # The same browser signing in as someone else now belongs to them
    row.user_id, row.p256dh, row.auth = user_id, p256dh, auth
    row.user_agent = (user_agent or "")[:300] or None
    await db.flush()
    return row


async def unsubscribe(db: AsyncSession, user_id: int, endpoint: str) -> None:
    row = (await db.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint))).scalar_one_or_none()
    if row is not None and row.user_id == user_id:
        await db.delete(row)
        await db.flush()


async def devices(db: AsyncSession, user_id: int) -> list[PushSubscription]:
    return list((await db.execute(select(PushSubscription).where(PushSubscription.user_id == user_id))).scalars())


def _post(sub: PushSubscription, payload: str) -> None:
    webpush(
        {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
        data=payload,
        vapid_private_key=settings.VAPID_PRIVATE_KEY,
        vapid_claims={"sub": _subject()},
        ttl=TTL,
        timeout=10,
    )


async def send(db: AsyncSession, user_id: int, title: str, body: str, *, url: str = "/assistant",
               tag: Optional[str] = None) -> int:
    """Notify every device of the user. Returns how many took it; dead subscriptions are removed."""
    if not configured():
        return 0
    payload = json.dumps({"title": title[:100], "body": body[:300], "url": url, "tag": tag})
    sent = 0
    for sub in await devices(db, user_id):
        try:
            await asyncio.to_thread(_post, sub, payload)
        except WebPushException as exc:
            status = getattr(exc.response, "status_code", None)
            if status in GONE:
                await db.delete(sub)
            else:
                log.warning("push to %s failed: %s", urlparse(sub.endpoint).netloc, status or exc)
            continue
        except Exception as exc:  # noqa: BLE001 - one bad device mustn't stop the others
            log.warning("push to %s failed: %s", urlparse(sub.endpoint).netloc, exc)
            continue
        sub.last_used_at = datetime.utcnow()
        sent += 1
    await db.flush()
    return sent
