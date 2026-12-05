"""Background job queue (arq on Redis). Without REDIS_URL nothing is queued and
callers fall back to doing the work in the request."""
from datetime import datetime
from typing import Optional
from app.core.config import settings

HEARTBEAT_KEY = "finora:worker:heartbeat"

_pool = None


def redis_configured() -> bool:
    return bool(settings.REDIS_URL.strip())


def redis_settings():
    from arq.connections import RedisSettings
    return RedisSettings.from_dsn(settings.REDIS_URL.strip())


async def get_pool():
    global _pool
    if _pool is None and redis_configured():
        from arq import create_pool
        _pool = await create_pool(redis_settings())
    return _pool


async def enqueue(function: str, *args, **kwargs) -> Optional[str]:
    """Queue a job for the worker. Returns the job id, or None if there is no queue."""
    pool = await get_pool()
    if pool is None:
        return None
    job = await pool.enqueue_job(function, *args, **kwargs)
    return job.job_id if job else None


async def worker_heartbeat() -> Optional[datetime]:
    """When the worker last checked in, or None if never / no Redis."""
    pool = await get_pool()
    if pool is None:
        return None
    raw = await pool.get(HEARTBEAT_KEY)
    if not raw:
        return None
    return datetime.fromisoformat(raw.decode() if isinstance(raw, bytes) else raw)
