"""Background worker for the assistant. Run with:

    arq app.worker.WorkerSettings

It needs the same environment as the API (DATABASE_URL, REDIS_URL, TOKEN_ENCRYPTION_KEY,
GOOGLE_*, DEEPSEEK_API_KEY).
"""
import logging
from datetime import datetime
from arq import cron
from sqlalchemy import and_, select
from app.core import actions as action_log
from app.core import mail, push, tasks
from app.core.config import settings
from app.core.queue import HEARTBEAT_KEY, redis_settings
from app.db.session import async_session_maker
from app.integrations import deepseek
from app.models.assistant import AssistantAction, AssistantSettings, ConnectedAccount
from app.models.user import User
# Make sure every table is registered before the worker touches the database
from app.api.v1 import api as _api  # noqa: F401

log = logging.getLogger(__name__)


async def execute_action(ctx, action_id: int) -> str:
    """Run one approved action. Anything not approved is left alone."""
    async with async_session_maker() as db:
        action = await db.get(AssistantAction, action_id, with_for_update=db.bind.dialect.name == "postgresql")
        if action is None:
            return "missing"
        if action.status != "approved":
            return f"skipped ({action.status})"
        await action_log.execute(db, action)
        await db.commit()
        return action.status


async def sync_account(ctx, account_id: int) -> dict:
    async with async_session_maker() as db:
        account = await db.get(ConnectedAccount, account_id)
        if account is None:
            return {"error": "missing"}
        result = await mail.sync_account(db, account)
        await db.commit()
        return result


async def read_old_receipts(ctx, account_id: int) -> dict:
    async with async_session_maker() as db:
        account = await db.get(ConnectedAccount, account_id)
        if account is None:
            return {"error": "missing"}
        result = await mail.read_old_receipts(db, account)
        await db.commit()
        return result


async def _enabled_users(db) -> list[AssistantSettings]:
    return list((await db.execute(select(AssistantSettings).where(AssistantSettings.enabled.is_(True)))).scalars())


async def sync_all(ctx) -> int:
    """Every 15 minutes: sync each working Gmail account of users who turned the assistant on."""
    async with async_session_maker() as db:
        user_ids = [p.user_id for p in await _enabled_users(db)]
        if not user_ids:
            return 0
        ids = list((await db.execute(select(ConnectedAccount.id).where(and_(
            ConnectedAccount.user_id.in_(user_ids), ConnectedAccount.provider == "google",
            ConnectedAccount.status == "active",
        )))).scalars())
    for account_id in ids:
        try:
            await sync_account(ctx, account_id)
        except Exception:  # noqa: BLE001 - one account failing mustn't stop the rest
            log.exception("sync failed for account %s", account_id)
    return len(ids)


async def briefings(ctx) -> int:
    """Every 5 minutes: write the morning briefing for anyone whose briefing time has come."""
    if not deepseek.llm_configured():
        return 0
    made = 0
    async with async_session_maker() as db:
        for prefs in await _enabled_users(db):
            try:
                if not await mail.briefing_due(db, prefs):
                    continue
                accounts = (await db.execute(select(ConnectedAccount).where(and_(
                    ConnectedAccount.user_id == prefs.user_id, ConnectedAccount.status == "active",
                )))).scalars().all()
                if not accounts:
                    continue
                for account in accounts:
                    await mail.sync_account(db, account)
                user = await db.get(User, prefs.user_id)
                brief = await mail.make_briefing(db, user, prefs)
                await push.send(db, prefs.user_id, "Your morning briefing", brief.content.splitlines()[0][:200],
                                url="/assistant", tag="briefing")
                await db.commit()
                made += 1
            except Exception:  # noqa: BLE001
                await db.rollback()
                log.exception("briefing failed for user %s", prefs.user_id)
    return made


async def send_reminders(ctx) -> int:
    """Every minute: push reminders that are due to the user's phone or computer."""
    async with async_session_maker() as db:
        sent = await tasks.push_reminders(db)
        await db.commit()
    return sent


async def heartbeat(ctx) -> None:
    await ctx["redis"].set(HEARTBEAT_KEY, datetime.utcnow().isoformat(), ex=600)


async def startup(ctx) -> None:
    await heartbeat(ctx)


class WorkerSettings:
    functions = [execute_action, sync_account, read_old_receipts]
    cron_jobs = [
        cron(heartbeat, second=0),  # every minute
        cron(send_reminders, second=5, timeout=50),
        cron(sync_all, minute={0, 15, 30, 45}, timeout=600),
        cron(briefings, minute=set(range(2, 60, 5)), timeout=600),
    ]
    on_startup = startup
    max_tries = 3
    job_timeout = 300
    redis_settings = redis_settings() if settings.REDIS_URL.strip() else None
