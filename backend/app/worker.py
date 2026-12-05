"""Background worker for the assistant. Run with:

    arq app.worker.WorkerSettings

It needs the same environment as the API (DATABASE_URL, REDIS_URL, TOKEN_ENCRYPTION_KEY).
"""
from datetime import datetime
from arq import cron
from app.core import actions as action_log
from app.core.config import settings
from app.core.queue import HEARTBEAT_KEY, redis_settings
from app.db.session import async_session_maker
from app.models.assistant import AssistantAction
# Make sure every table is registered before the worker touches the database
from app.api.v1 import api as _api  # noqa: F401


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


async def heartbeat(ctx) -> None:
    await ctx["redis"].set(HEARTBEAT_KEY, datetime.utcnow().isoformat(), ex=600)


async def startup(ctx) -> None:
    await heartbeat(ctx)


class WorkerSettings:
    functions = [execute_action]
    cron_jobs = [cron(heartbeat, second=0)]  # every minute
    on_startup = startup
    max_tries = 3
    job_timeout = 300
    redis_settings = redis_settings() if settings.REDIS_URL.strip() else None
