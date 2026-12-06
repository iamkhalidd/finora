from datetime import datetime, timedelta
from typing import List, Optional
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import and_, delete as sa_delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.v1.deps import get_current_user
from app.core import actions as action_log
from app.core import agent, mail, money, push, schedule, tasks
from app.core.config import settings
from app.core.crypto import encryption_configured
from app.core.queue import enqueue, redis_configured, worker_heartbeat
from app.db.session import get_db
from app.integrations import deepseek, google
from app.models.assistant import (
    AssistantAction, AssistantBriefing, AssistantChat, AssistantChatMessage, ConnectedAccount, EmailMessage,
)
from app.models.user import User
from app.schemas.assistant import (
    ActionEdit, AssistantActionOut, CalendarOut, AssistantSettingsOut, AssistantSettingsUpdate, AssistantStatus,
    BriefingOut, ChatMessageIn, ChatOut, ChatSummaryOut, ConnectedAccountOut, DraftRequest, EmailOut,
    FollowUpOut, MoneyItemOut, MoneyOverview, SyncResult, TaskIn, TaskOut, TaskUpdate,
    PushEndpointIn, PushStatus, PushSubscriptionIn, PushTestResult,
)

router = APIRouter()

ACTION_STATUSES = {"proposed", "approved", "rejected", "executed", "failed"}


async def _own_action(db: AsyncSession, user: User, action_id: int) -> AssistantAction:
    action = await db.get(AssistantAction, action_id)
    if action is None or action.user_id != user.id:
        raise HTTPException(status_code=404, detail="Action not found")
    return action


async def _own_account(db: AsyncSession, user: User, account_id: int) -> ConnectedAccount:
    account = await db.get(ConnectedAccount, account_id)
    if account is None or account.user_id != user.id:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


async def _own_email(db: AsyncSession, user: User, email_id: int) -> EmailMessage:
    email = await db.get(EmailMessage, email_id)
    if email is None or email.user_id != user.id:
        raise HTTPException(status_code=404, detail="Email not found")
    return email


async def _queue_or_none(function: str, *args) -> Optional[str]:
    if not redis_configured():
        return None
    try:
        return await enqueue(function, *args)
    except Exception:  # noqa: BLE001 - callers fall back to doing it now
        return None


# --- Settings and status ----------------------------------------------------

@router.get("/settings", response_model=AssistantSettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await mail.settings_for(db, user.id)


@router.put("/settings", response_model=AssistantSettingsOut)
async def update_settings(
    body: AssistantSettingsUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
):
    row = await mail.settings_for(db, user.id)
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
        gmail_configured=google.google_configured(),
        ai_configured=deepseek.llm_configured(),
    )


# --- Action log -------------------------------------------------------------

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


@router.patch("/actions/{action_id}", response_model=AssistantActionOut)
async def edit_action(
    action_id: int, body: ActionEdit, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
):
    """Change the text of a drafted reply before approving it."""
    action = await _own_action(db, user, action_id)
    if action.status != "proposed" or action.kind != "email.send":
        raise HTTPException(status_code=400, detail="Only waiting replies can be edited")
    action.payload = {**(action.payload or {}), "body": body.body.strip()}
    await db.flush()
    await db.refresh(action)
    return action


async def _decide(db: AsyncSession, user: User, action_id: int, approve: bool) -> AssistantAction:
    action = await _own_action(db, user, action_id)
    try:
        action_log.decide(action, approve)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await db.flush()
    if approve and await _queue_or_none("execute_action", action.id) is None:
        await action_log.execute(db, action)
    await db.refresh(action)
    return action


@router.post("/actions/{action_id}/approve", response_model=AssistantActionOut)
async def approve_action(action_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _decide(db, user, action_id, approve=True)


@router.post("/actions/{action_id}/reject", response_model=AssistantActionOut)
async def reject_action(action_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _decide(db, user, action_id, approve=False)


# --- Connected accounts -----------------------------------------------------

@router.get("/accounts", response_model=List[ConnectedAccountOut])
async def list_accounts(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    rows = await db.execute(
        select(ConnectedAccount).where(ConnectedAccount.user_id == user.id).order_by(ConnectedAccount.created_at)
    )
    return rows.scalars().all()


@router.delete("/accounts/{account_id}", status_code=204)
async def disconnect_account(account_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    account = await _own_account(db, user, account_id)
    label = f"{account.provider} account {account.account_email}"
    if account.provider == "google":
        await google.revoke(account)
    for email in (await db.execute(select(EmailMessage).where(EmailMessage.account_id == account.id))).scalars():
        await db.delete(email)
    await db.delete(account)
    await action_log.propose(db, user.id, "note", f"Disconnected {label}", requires_approval=False, source="user")


@router.post("/accounts/{account_id}/sync", response_model=SyncResult)
async def sync_now(account_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    account = await _own_account(db, user, account_id)
    if await _queue_or_none("sync_account", account.id):
        return SyncResult(queued=True)
    result = await mail.sync_account(db, account)
    return SyncResult(queued=False, **result)


@router.post("/accounts/{account_id}/read-old-receipts")
async def read_old_receipts(account_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Read receipts and bills from the last 60 days once (the sync only keeps two weeks)."""
    account = await _own_account(db, user, account_id)
    if not deepseek.llm_configured():
        raise HTTPException(status_code=503, detail="The AI key isn't set on the server yet")
    if await _queue_or_none("read_old_receipts", account.id):
        return {"queued": True}
    try:
        return {"queued": False, **await mail.read_old_receipts(db, account)}
    except google.GoogleError as exc:
        raise HTTPException(status_code=502, detail=str(exc)[:200])


@router.get("/google/connect")
async def google_connect(user: User = Depends(get_current_user)):
    if not google.google_configured():
        raise HTTPException(status_code=503, detail="Gmail isn't set up on the server yet")
    if not encryption_configured():
        raise HTTPException(status_code=503, detail="Token encryption isn't set up on the server yet")
    return {"url": google.authorization_url(user.id)}


def _back_to_app(**params) -> RedirectResponse:
    return RedirectResponse(f"{settings.frontend_url}/assistant?{urlencode(params)}", status_code=303)


@router.get("/google/callback", include_in_schema=False)
async def google_callback(
    code: Optional[str] = None, state: Optional[str] = None, error: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    """Google sends the browser here after the consent screen. The signed state says which user it is."""
    if error:
        return _back_to_app(gmail="cancelled" if error == "access_denied" else "error")
    user_id = google.read_state(state or "")
    user = await db.get(User, user_id) if user_id else None
    if not code or user is None:
        return _back_to_app(gmail="error")
    try:
        tokens = await google.exchange_code(code)
    except google.GoogleError:
        return _back_to_app(gmail="error")
    granted = set((tokens.get("scope") or "").split())
    if "https://www.googleapis.com/auth/gmail.readonly" not in granted:
        return _back_to_app(gmail="missing_access")
    account = (await db.execute(select(ConnectedAccount).where(and_(
        ConnectedAccount.user_id == user.id, ConnectedAccount.provider == "google",
        ConnectedAccount.account_email == tokens["email"],
    )))).scalar_one_or_none()
    if account is None:
        account = ConnectedAccount(user_id=user.id, provider="google", account_email=tokens["email"], scopes=[])
        db.add(account)
    google.store_tokens(account, tokens)
    account.status, account.last_error = "active", None
    await db.flush()
    await action_log.propose(
        db, user.id, "note", f"Connected Gmail {tokens['email']}", requires_approval=False, source="user",
    )
    await db.commit()
    await _queue_or_none("sync_account", account.id)
    return _back_to_app(gmail="connected")


# --- Inbox, drafts, follow-ups, briefing -------------------------------------

@router.get("/inbox", response_model=List[EmailOut])
async def inbox(
    view: str = Query(default="needs_reply", pattern="^(needs_reply|important|all)$"),
    limit: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    conditions = [EmailMessage.user_id == user.id, EmailMessage.is_sent.is_(False)]
    if view == "needs_reply":
        conditions += [EmailMessage.needs_reply.is_(True), EmailMessage.done.is_(False)]
    elif view == "important":
        conditions += [EmailMessage.priority == "high", EmailMessage.done.is_(False)]
    query = select(EmailMessage).where(and_(*conditions)).order_by(EmailMessage.received_at.desc()).limit(limit)
    return (await db.execute(query)).scalars().all()


@router.post("/inbox/{email_id}/done", response_model=EmailOut)
async def mark_done(email_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    email = await _own_email(db, user, email_id)
    email.done = True
    await db.flush()
    return email


@router.post("/inbox/{email_id}/draft", response_model=AssistantActionOut)
async def draft(
    email_id: int, body: DraftRequest, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
):
    email = await _own_email(db, user, email_id)
    if email.is_sent:
        raise HTTPException(status_code=400, detail="That's an email you sent")
    try:
        action = await mail.propose_reply(db, user, email, body.instructions)
    except deepseek.LLMNotConfigured:
        raise HTTPException(status_code=503, detail="AI drafting isn't set up on the server yet")
    except deepseek.LLMError:
        raise HTTPException(status_code=502, detail="Couldn't write a draft right now. Try again in a minute.")
    await db.refresh(action)
    return action


@router.get("/follow-ups", response_model=List[FollowUpOut])
async def list_follow_ups(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await mail.follow_ups(db, user.id)


@router.post("/follow-ups/{email_id}/nudge", response_model=AssistantActionOut)
async def nudge(email_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Draft a follow-up to an email nobody answered; it is sent only when approved."""
    email = await _own_email(db, user, email_id)
    try:
        action = await mail.propose_nudge(db, user, email)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except deepseek.LLMNotConfigured:
        raise HTTPException(status_code=503, detail="AI drafting isn't set up on the server yet")
    except deepseek.LLMError:
        raise HTTPException(status_code=502, detail="Couldn't write a draft right now. Try again in a minute.")
    await db.refresh(action)
    return action


# --- Tasks and reminders ----------------------------------------------------

async def _task_out(db: AsyncSession, user: User, rows) -> List[dict]:
    prefs = await mail.settings_for(db, user.id)
    return await tasks.dicts(db, rows, prefs.timezone)


@router.get("/tasks", response_model=List[TaskOut])
async def list_tasks(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _task_out(db, user, await tasks.listing(db, user.id))


@router.post("/tasks", response_model=TaskOut)
async def add_task(body: TaskIn, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    prefs = await mail.settings_for(db, user.id)
    try:
        task = await tasks.add(
            db, user.id, body.title, due_on=body.due_on, notes=body.notes,
            remind_at=tasks.reminder(body.due_on, tasks.parse_time(body.remind_time), prefs.timezone),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return (await _task_out(db, user, [task]))[0]


@router.patch("/tasks/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: int, body: TaskUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
):
    prefs = await mail.settings_for(db, user.id)
    sent = body.model_fields_set
    try:
        task = await tasks.own(db, user.id, task_id)
        if "title" in sent and body.title is not None:
            task.title = tasks.clean_title(body.title)
        if "notes" in sent:
            task.notes = " ".join((body.notes or "").split()) or None
        if "due_on" in sent:
            task.due_on = body.due_on
        if "remind_time" in sent or ("due_on" in sent and task.remind_at):
            if "remind_time" in sent:
                at = tasks.parse_time(body.remind_time)
            else:  # the date moved: keep the reminder's time of day
                at = tasks.to_local(task.remind_at, prefs.timezone).time()
            task.remind_at = tasks.reminder(task.due_on, at, prefs.timezone)
            task.reminded_at = None
        if "status" in sent and body.status is not None:
            tasks.set_status(task, body.status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await db.flush()
    return (await _task_out(db, user, [task]))[0]


@router.post("/tasks/reminders", response_model=List[TaskOut])
async def due_reminders(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Reminders that are due now. Each one is handed out once, so the app can show it."""
    return await _task_out(db, user, await tasks.claim_reminders(db, user.id))


# --- Push notifications -----------------------------------------------------

@router.get("/push", response_model=PushStatus)
async def push_status(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    if not push.configured():
        return PushStatus(configured=False)
    return PushStatus(configured=True, public_key=settings.VAPID_PUBLIC_KEY, devices=len(await push.devices(db, user.id)))


@router.post("/push/subscribe", response_model=PushStatus)
async def push_subscribe(
    body: PushSubscriptionIn, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
):
    if not push.configured():
        raise HTTPException(status_code=503, detail="Notifications aren't set up on the server yet")
    try:
        await push.subscribe(db, user.id, body.endpoint, body.keys.p256dh, body.keys.auth, request.headers.get("user-agent"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return PushStatus(configured=True, public_key=settings.VAPID_PUBLIC_KEY, devices=len(await push.devices(db, user.id)))


@router.post("/push/unsubscribe", response_model=PushStatus)
async def push_unsubscribe(body: PushEndpointIn, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    await push.unsubscribe(db, user.id, body.endpoint)
    return PushStatus(configured=push.configured(), public_key=settings.VAPID_PUBLIC_KEY or None,
                      devices=len(await push.devices(db, user.id)))


@router.post("/push/test", response_model=PushTestResult)
async def push_test(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    sent = await push.send(db, user.id, "Finora", "Notifications work. Reminders will show up like this.",
                           url="/assistant", tag="test")
    return PushTestResult(sent=sent)


@router.get("/money", response_model=MoneyOverview)
async def money_overview(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Bills and renewals coming up, subscriptions, and receipts read from email."""
    prefs = await mail.settings_for(db, user.id)
    return await money.overview(db, user.id, mail.local_now(prefs).date())


@router.post("/money/{item_id}/dismiss", response_model=MoneyItemOut)
async def money_dismiss(item_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    item = await money.dismiss(db, user.id, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Not found")
    return money.item_dict(item)


@router.get("/calendar", response_model=CalendarOut)
async def calendar_days(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    """Today's and tomorrow's events, read live from Google Calendar."""
    prefs = await mail.settings_for(db, user.id)
    today = mail.local_now(prefs).date()
    has_google = (await db.execute(select(ConnectedAccount.id).where(and_(
        ConnectedAccount.user_id == user.id, ConnectedAccount.provider == "google",
    )).limit(1))).scalar_one_or_none()
    if has_google is None:
        return CalendarOut(status="no_account")
    try:
        found = await schedule.events(db, user.id, prefs.timezone, today, today + timedelta(days=1))
    except google.CalendarAccessNeeded as exc:
        return CalendarOut(status="needs_access", message=str(exc))
    except google.GoogleError as exc:
        return CalendarOut(status="error", message=str(exc)[:200])
    days = [today, today + timedelta(days=1)]
    return CalendarOut(status="ready", days=[
        {"date": d, "events": [e for e in found if e["start"].date() <= d and (
            # an all-day or multi-day event shows on each day it covers
            (e["end"] or e["start"]) > datetime.combine(d, datetime.min.time()) or e["start"].date() == d
        )]}
        for d in days
    ])


@router.get("/briefing", response_model=Optional[BriefingOut])
async def latest_briefing(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return (await db.execute(
        select(AssistantBriefing).where(AssistantBriefing.user_id == user.id)
        .order_by(AssistantBriefing.created_at.desc()).limit(1)
    )).scalar_one_or_none()


@router.post("/briefing", response_model=BriefingOut)
async def briefing_now(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    prefs = await mail.settings_for(db, user.id)
    try:
        return await mail.make_briefing(db, user, prefs)
    except deepseek.LLMNotConfigured:
        raise HTTPException(status_code=503, detail="AI briefings aren't set up on the server yet")
    except deepseek.LLMError:
        raise HTTPException(status_code=502, detail="Couldn't write the briefing right now. Try again in a minute.")


# --- Chat -------------------------------------------------------------------

async def _own_chat(db: AsyncSession, user: User, chat_id: int) -> AssistantChat:
    chat = await db.get(AssistantChat, chat_id)
    if chat is None or chat.user_id != user.id:
        raise HTTPException(status_code=404, detail="Chat not found")
    return chat


async def _chat_out(db: AsyncSession, chat: AssistantChat) -> ChatOut:
    return ChatOut(id=chat.id, title=chat.title, updated_at=chat.updated_at, messages=await agent.chat_view(db, chat))


async def _say(db: AsyncSession, user: User, chat: AssistantChat, text: str) -> ChatOut:
    try:
        await agent.respond(db, user, chat, text.strip())
    except deepseek.LLMNotConfigured:
        raise HTTPException(status_code=503, detail="The AI isn't set up on the server yet")
    return await _chat_out(db, chat)


@router.get("/chats", response_model=List[ChatSummaryOut])
async def list_chats(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return (await db.execute(
        select(AssistantChat).where(AssistantChat.user_id == user.id)
        .order_by(AssistantChat.updated_at.desc()).limit(50)
    )).scalars().all()


@router.post("/chats", response_model=ChatOut)
async def start_chat(body: ChatMessageIn, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    if not deepseek.llm_configured():
        raise HTTPException(status_code=503, detail="The AI isn't set up on the server yet")
    title = " ".join(body.content.split())
    chat = AssistantChat(user_id=user.id, title=(title[:57] + "…") if len(title) > 60 else title)
    db.add(chat)
    await db.flush()
    return await _say(db, user, chat, body.content)


@router.get("/chats/{chat_id}", response_model=ChatOut)
async def get_chat(chat_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    return await _chat_out(db, await _own_chat(db, user, chat_id))


@router.post("/chats/{chat_id}/messages", response_model=ChatOut)
async def send_message(
    chat_id: int, body: ChatMessageIn, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
):
    return await _say(db, user, await _own_chat(db, user, chat_id), body.content)


@router.delete("/chats/{chat_id}", status_code=204)
async def delete_chat(chat_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    chat = await _own_chat(db, user, chat_id)
    await db.execute(sa_delete(AssistantChatMessage).where(AssistantChatMessage.chat_id == chat.id))
    await db.delete(chat)