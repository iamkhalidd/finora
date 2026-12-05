from datetime import datetime, timedelta
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.v1.deps import get_current_user
from app.core import actions as action_log
from app.core.crypto import encryption_configured
from app.core.queue import enqueue, redis_configured, worker_heartbeat
from app.db.session import get_db
from app.models.assistant import AssistantAction, AssistantSettings, ConnectedAccount
from app.models.user import User
from app.schemas.assistant import (
    AssistantActionOut, AssistantSettingsOut, AssistantSettingsUpdate, AssistantStatus, ConnectedAccountOut,
)

router = APIRouter()

ACTION_STATUSES = {"proposed", "approved", "rejected", "executed", "failed"}


async def _settings_for(db: AsyncSession, user: User) -> AssistantSettings:
    row = (await db.execute(select(AssistantSettings).where(AssistantSettings.user_id == user.id))).scalar_one_or_none()
    if row is None:
        row = AssistantSettings(user_id=user.id, excluded_senders=[], excluded_labels=[])
        db.add(row)
        await db.flush()
    return row


async def _own_action(db: AsyncSession, user: User, action_id: int) -> AssistantAction:
    action = await db.get(AssistantAction, action_id)
    if action is None or action.user_id != user.id:
        raise HTTPException(status_code=404, detail="Action not found")
    return action


@router.get("/settings", response_model=AssistantSettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _settings_for(db, user)


@router.put("/settings", response_model=AssistantSettingsOut)
async def update_settings(
    body: AssistantSettingsUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
):
    row = await _settings_for(db, user)
    for field, value in body.model_dump(exclude_unset=True).items():
        if field in ("enabled", "timezone", "briefing_time") and value is None:
            continue
        setattr(row, field, value)
    await db.flush()
    await db.refresh(row)
    return row


@router.get("/status", response_model=AssistantStatus)
async def get_status(user: User = Depends(get_current_user)):
    last_seen = None
    if redis_configured():
        try:
            last_seen = await worker_heartbeat()
        except Exception:  # noqa: BLE001 - Redis down shows as "worker offline"
            last_seen = None
    return AssistantStatus(
        queue_configured=redis_configured(),
        worker_last_seen=last_seen,
        worker_online=bool(last_seen and datetime.utcnow() - last_seen < timedelta(minutes=3)),
        encryption_configured=encryption_configured(),
    )


@router.get("/actions", response_model=List[AssistantActionOut])
async def list_actions(
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = select(AssistantAction).where(AssistantAction.user_id == user.id)
    if status:
        if status not in ACTION_STATUSES:
            raise HTTPException(status_code=422, detail="Unknown status")
        query = query.where(AssistantAction.status == status)
    query = query.order_by(AssistantAction.created_at.desc(), AssistantAction.id.desc()).limit(limit)
    return (await db.execute(query)).scalars().all()


async def _decide(db: AsyncSession, user: User, action_id: int, approve: bool) -> AssistantAction:
    action = await _own_action(db, user, action_id)
    try:
        action_log.decide(action, approve)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await db.flush()
    if approve:
        queued = None
        if redis_configured():
            try:
                queued = await enqueue("execute_action", action.id)
            except Exception:  # noqa: BLE001 - fall back to running it now
                queued = None
        if queued is None:
            await action_log.execute(db, action)
    await db.refresh(action)
    return action


@router.post("/actions/{action_id}/approve", response_model=AssistantActionOut)
async def approve_action(action_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _decide(db, user, action_id, approve=True)


@router.post("/actions/{action_id}/reject", response_model=AssistantActionOut)
async def reject_action(action_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _decide(db, user, action_id, approve=False)


@router.get("/accounts", response_model=List[ConnectedAccountOut])
async def list_accounts(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    rows = await db.execute(
        select(ConnectedAccount).where(ConnectedAccount.user_id == user.id).order_by(ConnectedAccount.created_at)
    )
    return rows.scalars().all()


@router.delete("/accounts/{account_id}", status_code=204)
async def disconnect_account(account_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    account = await db.get(ConnectedAccount, account_id)
    if account is None or account.user_id != user.id:
        raise HTTPException(status_code=404, detail="Account not found")
    await db.delete(account)
    await action_log.propose(
        db, user.id, "note", f"Disconnected {account.provider} account {account.account_email}",
        requires_approval=False, source="user",
    )
