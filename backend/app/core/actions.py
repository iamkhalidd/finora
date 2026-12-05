"""The assistant's action log and approval gate.

Every action the assistant takes is written to assistant_actions. Actions with outside
effects are created with requires_approval=True and only run after the user approves
them. Executors are registered per kind; a kind without an executor cannot run.
"""
from datetime import datetime
from typing import Awaitable, Callable, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.assistant import AssistantAction

Executor = Callable[[AsyncSession, AssistantAction], Awaitable[Optional[dict]]]
EXECUTORS: dict[str, Executor] = {}


def executor(kind: str):
    def register(fn: Executor) -> Executor:
        EXECUTORS[kind] = fn
        return fn
    return register


@executor("note")
async def _note(_db: AsyncSession, action: AssistantAction) -> dict:
    """A record with no outside effect, e.g. "summarised 12 emails"."""
    return {}


async def propose(
    db: AsyncSession, user_id: int, kind: str, summary: str, payload: Optional[dict] = None,
    requires_approval: bool = True, source: str = "assistant",
) -> AssistantAction:
    action = AssistantAction(
        user_id=user_id, kind=kind, summary=summary[:300], payload=payload or {},
        requires_approval=requires_approval, source=source,
        status="proposed" if requires_approval else "approved",
    )
    db.add(action)
    await db.flush()
    if kind == "note" and not requires_approval:
        await execute(db, action)  # a note is just a record: it's done the moment it's written
    return action


def decide(action: AssistantAction, approve: bool) -> None:
    if action.status != "proposed":
        raise ValueError("This action was already handled")
    action.status = "approved" if approve else "rejected"
    action.decided_at = datetime.utcnow()


async def execute(db: AsyncSession, action: AssistantAction) -> AssistantAction:
    """Run an approved action once. Failures are recorded on the action, not raised."""
    if action.status != "approved":
        return action
    run = EXECUTORS.get(action.kind)
    try:
        if run is None:
            raise RuntimeError(f"No executor for '{action.kind}'")
        action.result = await run(db, action) or {}
        action.status = "executed"
        action.error = None
    except Exception as exc:  # noqa: BLE001 - every failure belongs in the log
        action.status = "failed"
        action.error = str(exc)[:500] or exc.__class__.__name__
    action.executed_at = datetime.utcnow()
    await db.flush()
    return action
