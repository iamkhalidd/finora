"""The assistant's email work: sync from Gmail, triage, follow-ups, briefings, sending.

Nothing here sends mail on its own. Sending is the "email.send" action, which only runs
after the user approves it, and only to someone who is already part of that thread.
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core import actions as action_log
from app.core import alerts, bank_import, money, schedule, tasks
from app.integrations import deepseek, google
from app.models.email_import import ImportedTransaction
from app.models.assistant import (
    AssistantAction, AssistantBriefing, AssistantSettings, ConnectedAccount, EmailMessage, MoneyItem,
)
from app.models.user import User

log = logging.getLogger(__name__)

# Keep two weeks so follow-ups can see whether a sent email got an answer; skip bulk mail.
SYNC_QUERY = "newer_than:14d -in:spam -in:trash -in:draft -category:promotions -category:social"
SYNC_LIMIT = 300
# Gmail limits how fast one user can be read, so each run fetches at most this many
# new messages, a little apart. The first sync fills in over a few runs.
FETCH_PER_RUN = 60
FETCH_PAUSE = 0.2  # seconds between message reads
TRIAGE_WINDOW = timedelta(days=3)
TRIAGE_PER_RUN = 40
FOLLOW_UP_AFTER = timedelta(days=2)
# Bank emails already looked at for a transaction. Kept in labels: the table has no column for it.
ALERT_CHECKED = "FINORA_ALERT_CHECKED_2"
# Read by an older version of the alert reader; read again (v1 lost descriptions)
OLD_ALERT_MARKERS = ("FINORA_ALERT_CHECKED",)
ALERT_BACKFILL_PER_RUN = 30
WAT = timedelta(hours=1)  # bank alert times are Lagos time


def email_dict(e: EmailMessage) -> dict:
    return {c: getattr(e, c) for c in (
        "from_addr", "from_name", "subject", "snippet", "body_excerpt", "received_at",
        "summary", "priority", "needs_reply",
    )}


def is_excluded(parsed: dict, settings_row: AssistantSettings) -> bool:
    sender = (parsed.get("from_addr") or "").lower()
    domain = sender.rpartition("@")[2]
    for rule in settings_row.excluded_senders or []:
        rule = rule.lower().lstrip("@")
        if sender == rule or domain == rule or domain.endswith("." + rule):
            return True
    labels = {label.lower() for label in parsed.get("labels", [])}
    return any(label.lower() in labels for label in settings_row.excluded_labels or [])


async def settings_for(db: AsyncSession, user_id: int) -> AssistantSettings:
    row = (await db.execute(select(AssistantSettings).where(AssistantSettings.user_id == user_id))).scalar_one_or_none()
    if row is None:
        row = AssistantSettings(user_id=user_id, excluded_senders=[], excluded_labels=[])
        db.add(row)
        await db.flush()
    return row


async def sync_account(db: AsyncSession, account: ConnectedAccount) -> dict:
    """Fetch new mail for one account and triage it. Errors are recorded on the account."""
    user = await db.get(User, account.user_id)
    prefs = await settings_for(db, account.user_id)
    new = triaged = alerts_found = 0
    receipts = {"read": 0, "matched": 0}
    try:
        ids = await google.list_message_ids(account, SYNC_QUERY, SYNC_LIMIT)
        known = set((await db.execute(
            select(EmailMessage.gmail_id).where(EmailMessage.account_id == account.id)
        )).scalars())
        todo = [gmail_id for gmail_id in ids if gmail_id not in known][:FETCH_PER_RUN]  # newest first
        try:
            for i, gmail_id in enumerate(todo):
                if i:
                    await asyncio.sleep(FETCH_PAUSE)
                raw = await google.get_message(account, gmail_id)
                parsed = google.parse_message(raw)
                if not parsed["is_sent"] and is_excluded(parsed, prefs):
                    continue
                row = EmailMessage(user_id=account.user_id, account_id=account.id, **parsed)
                db.add(row)
                new += 1
                if not row.is_sent and bank_import.bank_sender(row.from_addr or ""):
                    alerts_found += await import_alert(db, row, raw)
            alerts_found += await backfill_alerts(db, account)
        except google.RateLimited:
            log.info("Gmail rate limit for account %s after %s new messages; continuing next run", account.id, new)
        await db.flush()
        # Sort what arrived even when Gmail cut the run short
        triaged = await triage_pending(db, account.user_id, user.name if user else "the user")
        try:
            receipts = await money.process(db, account.user_id)
        except deepseek.LLMNotConfigured:
            pass
        account.status, account.last_error = "active", None
    except google.ReconnectNeeded as exc:
        account.status, account.last_error = "error", str(exc)[:500]
    except google.GoogleError as exc:
        account.last_error = str(exc)[:500]
    account.last_sync_at = datetime.utcnow()
    await db.flush()
    return {"new": new, "triaged": triaged, "transactions": alerts_found, "receipts_matched": receipts["matched"],
            "error": account.last_error}


def _naira(amount: float) -> str:
    return f"₦{amount:,.2f}"


async def import_alert(db: AsyncSession, row: EmailMessage, raw: dict) -> int:
    """Put the transaction from a bank alert email in "To review". Returns 1 for a new one.

    Alert emails are read here, without AI, and never go to triage or the briefing."""
    if ALERT_CHECKED in (row.labels or []):
        return 0
    row.labels = [*(row.labels or []), ALERT_CHECKED]
    email = alerts.EmailMessage(
        sender=row.from_addr or "", subject=row.subject or "", text=google.alert_text(raw),
        date=row.received_at + WAT if row.received_at else None,
    )
    try:
        item, duplicate = await bank_import.store_alert(db, row.user_id, email, source="gmail", keep_unreadable=False)
    except (ValueError, TypeError, AttributeError, IndexError) as exc:  # an alert layout the reader trips on
        log.warning("couldn't read bank email %s: %s", row.id, exc)
        return 0
    if item is None:
        return 0  # a bank email, but not a transaction (login alert, promo): triage as usual
    if not duplicate and item.status == "pending" and item.amount and item.type:
        # Straight into the transactions; the user sorts categories later if they want
        await bank_import.record(db, item)
    kind = "Money in" if item.type == "income" else "Money out"
    row.category, row.priority, row.needs_reply = "bank_alert", "low", False
    row.summary = f"{kind}: {_naira(item.amount or 0)} {item.description or ''}".strip()[:500]
    row.triaged_at = datetime.utcnow()
    return 0 if duplicate else 1


async def backfill_alerts(db: AsyncSession, account: ConnectedAccount) -> int:
    """Bank emails synced before alerts were read from Gmail: read them once now."""
    rows = (await db.execute(
        select(EmailMessage).where(and_(
            EmailMessage.account_id == account.id, EmailMessage.is_sent.is_(False),
        )).order_by(EmailMessage.received_at.desc())
    )).scalars().all()
    old = [r for r in rows if set(OLD_ALERT_MARKERS) & set(r.labels or [])]
    if old:
        # Drop what the old reader left waiting in To review (added or dismissed ones stay)
        await db.execute(delete(ImportedTransaction).where(and_(
            ImportedTransaction.user_id == account.user_id, ImportedTransaction.source == "gmail",
            ImportedTransaction.status == "pending",
        )))
        for r in old:
            r.labels = [label for label in r.labels if label not in OLD_ALERT_MARKERS]
        await db.flush()
    # Alerts from Gmail that were left waiting for review before they were added automatically
    await db.flush()  # the session doesn't autoflush: alerts recorded this run must show as added
    waiting = (await db.execute(select(ImportedTransaction).where(and_(
        ImportedTransaction.user_id == account.user_id, ImportedTransaction.source == "gmail",
        ImportedTransaction.status == "pending",
    )))).scalars().all()
    for item in waiting:
        if item.status == "pending" and item.amount and item.type:
            await bank_import.record(db, item)
    todo = [r for r in rows if ALERT_CHECKED not in (r.labels or []) and bank_import.bank_sender(r.from_addr or "")]
    found = 0
    for i, row in enumerate(todo[:ALERT_BACKFILL_PER_RUN]):
        if i:
            await asyncio.sleep(FETCH_PAUSE)
        found += await import_alert(db, row, await google.get_message(account, row.gmail_id))
    return found


async def triage_pending(db: AsyncSession, user_id: int, user_name: str) -> int:
    if not deepseek.llm_configured():
        return 0
    pending = (await db.execute(
        select(EmailMessage).where(and_(
            EmailMessage.user_id == user_id,
            EmailMessage.is_sent.is_(False),
            EmailMessage.triaged_at.is_(None),
            EmailMessage.received_at >= datetime.utcnow() - TRIAGE_WINDOW,
        )).order_by(EmailMessage.received_at.desc()).limit(TRIAGE_PER_RUN)
    )).scalars().all()
    done = 0
    for e in pending:
        try:
            result = await deepseek.triage(email_dict(e), user_name)
        except deepseek.LLMError as exc:
            log.warning("triage failed for email %s: %s", e.id, exc)
            continue
        e.category, e.priority = result["category"], result["priority"]
        e.needs_reply, e.summary = result["needs_reply"], result["summary"]
        e.triaged_at = datetime.utcnow()
        await tasks.from_email(db, e, result.get("task"))
        done += 1
    await db.flush()
    return done


async def follow_ups(db: AsyncSession, user_id: int) -> list[dict]:
    """Threads where the user wrote last, a while ago, and nobody has answered."""
    rows = (await db.execute(
        select(EmailMessage).where(EmailMessage.user_id == user_id).order_by(EmailMessage.received_at)
    )).scalars().all()
    latest: dict[str, EmailMessage] = {}
    for e in rows:
        latest[e.thread_id] = e
    now = datetime.utcnow()
    out = []
    for e in latest.values():
        if e.is_sent and not e.done and now - e.received_at >= FOLLOW_UP_AFTER and e.to_addrs:
            out.append({
                "email_id": e.id, "thread_id": e.thread_id, "subject": e.subject or "(no subject)",
                "to": e.to_addrs[0], "sent_at": e.received_at, "days": (now - e.received_at).days,
            })
    return sorted(out, key=lambda f: f["sent_at"])


def local_now(prefs: AssistantSettings) -> datetime:
    return datetime.now(ZoneInfo(prefs.timezone))


async def make_briefing(db: AsyncSession, user: User, prefs: AssistantSettings) -> AssistantBriefing:
    since = datetime.utcnow() - timedelta(days=1)
    emails = (await db.execute(
        select(EmailMessage).where(and_(
            EmailMessage.user_id == user.id, EmailMessage.is_sent.is_(False),
            EmailMessage.received_at >= since, EmailMessage.done.is_(False),
            or_(EmailMessage.category.is_(None), EmailMessage.category != "bank_alert"),
        )).order_by(EmailMessage.needs_reply.desc(), EmailMessage.received_at.desc())
    )).scalars().all()
    waiting = await follow_ups(db, user.id)
    local_date = local_now(prefs).date().isoformat()
    content = await deepseek.briefing(user.name, local_date, [email_dict(e) for e in emails], waiting)
    added = (await db.execute(select(func.count(ImportedTransaction.id)).where(and_(
        ImportedTransaction.user_id == user.id, ImportedTransaction.source == "gmail",
        ImportedTransaction.status == "approved", ImportedTransaction.created_at >= since,
    )))).scalar_one()
    if added:
        s = "" if added == 1 else "s"
        content = f"{content.rstrip()}\n\n{added} bank transaction{s} from your email {'was' if added == 1 else 'were'} added to Transactions since yesterday."
    today = local_now(prefs).date()
    try:
        day = schedule.briefing_lines(await schedule.events(db, user.id, prefs.timezone, today, today))
    except google.GoogleError as exc:  # no calendar access (yet), or Google is down: brief without it
        log.info("no calendar for the briefing: %s", exc)
        day = None
    if day:
        content = f"{content.rstrip()}\n\nToday's calendar:\n" + "\n".join(f"- {line}" for line in day)
    elif day is not None:
        content = f"{content.rstrip()}\n\nNothing on your calendar today."
    todo = tasks.briefing_lines(await tasks.listing(db, user.id), today, prefs.timezone)
    if todo:
        content = f"{content.rstrip()}\n\nTo do:\n" + "\n".join(f"- {line}" for line in todo)
    soon = money.briefing_lines(await money.upcoming(db, user.id, today), today)
    if soon:
        content = f"{content.rstrip()}\n\nMoney coming up:\n" + "\n".join(f"- {line}" for line in soon)
    row = AssistantBriefing(user_id=user.id, local_date=local_date, content=content)
    db.add(row)
    needs = sum(1 for e in emails if e.needs_reply)
    await action_log.propose(
        db, user.id, "note", f"Briefing: {len(emails)} new emails, {needs} need a reply, {len(waiting)} waiting on others",
        requires_approval=False, source="system",
    )
    await db.flush()
    return row


async def briefing_due(db: AsyncSession, prefs: AssistantSettings) -> bool:
    now = local_now(prefs)
    hour, minute = map(int, prefs.briefing_time.split(":"))
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if not (start <= now < start + timedelta(hours=3)):
        return False
    exists = (await db.execute(select(AssistantBriefing.id).where(and_(
        AssistantBriefing.user_id == prefs.user_id, AssistantBriefing.local_date == now.date().isoformat(),
    )))).first()
    return exists is None


async def propose_reply(db: AsyncSession, user: User, email: EmailMessage, instructions: Optional[str]) -> AssistantAction:
    thread = (await db.execute(
        select(EmailMessage).where(and_(
            EmailMessage.account_id == email.account_id, EmailMessage.thread_id == email.thread_id,
            EmailMessage.id != email.id, EmailMessage.received_at <= email.received_at,
        )).order_by(EmailMessage.received_at)
    )).scalars().all()
    body = await deepseek.draft_reply(email_dict(email), [email_dict(m) for m in thread], user.name, instructions)
    to = email.reply_to or email.from_addr
    who = email.from_name or to
    return await action_log.propose(
        db, user.id, "email.send", f"Reply to {who}: {email.subject or '(no subject)'}"[:300],
        payload={
            "email_id": email.id, "account_id": email.account_id, "thread_id": email.thread_id,
            "to": to, "subject": email.subject or "", "body": body,
            "in_reply_to": email.message_id_header,
        },
    )


async def propose_nudge(db: AsyncSession, user: User, email: EmailMessage) -> AssistantAction:
    """A follow-up to an email the user sent that nobody answered, for the user to approve."""
    if not email.is_sent or not email.to_addrs:
        raise ValueError("Only an email you sent can be followed up")
    days = max(0, (datetime.utcnow() - email.received_at).days)
    body = await deepseek.draft_nudge(email_dict(email), user.name, days)
    to = email.to_addrs[0]
    subject = email.subject or ""
    return await action_log.propose(
        db, user.id, "email.send", f"Follow up with {to}: {subject or '(no subject)'}"[:300],
        payload={
            "email_id": email.id, "account_id": email.account_id, "thread_id": email.thread_id,
            "to": to, "subject": subject, "body": body, "in_reply_to": email.message_id_header,
        },
    )


async def thread_addresses(db: AsyncSession, account_id: int, thread_id: str) -> set[str]:
    rows = (await db.execute(select(EmailMessage).where(and_(
        EmailMessage.account_id == account_id, EmailMessage.thread_id == thread_id,
    )))).scalars().all()
    found: set[str] = set()
    for e in rows:
        found.update(a for a in (e.from_addr, e.reply_to) if a)
        found.update(e.to_addrs or [])
    return found


@action_log.executor("email.send")
async def _send(db: AsyncSession, action: AssistantAction) -> dict:
    p = action.payload or {}
    account = await db.get(ConnectedAccount, p["account_id"]) if p.get("account_id") else None
    if account is None or account.user_id != action.user_id:
        raise RuntimeError("The email account is no longer connected")
    to = (p.get("to") or "").strip().lower()
    if not to or to not in await thread_addresses(db, account.id, p.get("thread_id", "")):
        raise RuntimeError(f"Refused: {to or 'no recipient'} is not part of this email thread")
    body = (p.get("body") or "").strip()
    if not body:
        raise RuntimeError("The reply is empty")
    raw = google.build_reply(to, p.get("subject", ""), body, p.get("in_reply_to"), None)
    sent = await google.send_message(account, raw, p.get("thread_id"))
    original = await db.get(EmailMessage, p.get("email_id"))
    if original is not None and original.user_id == action.user_id:
        original.done = True
    return {"gmail_id": sent.get("id")}


# Receipts, invoices, renewals and bills by their subject line: words like "subscription" or
# "due" in the body match half of all newsletters. Bank emails are left out later: alerts
# have their own reader.
OLD_RECEIPTS_QUERY = (
    'subject:(receipt OR invoice OR "payment successful" OR "payment receipt" OR "order confirmed" OR '
    '"order confirmation" OR renews OR renewal OR "subscription is confirmed" OR "amount due" OR repayment OR bill) '
    "-category:promotions -category:social -in:spam -in:trash -in:draft"
)
OLD_RECEIPTS_LIMIT = 40


async def read_old_receipts(db: AsyncSession, account: ConnectedAccount, days: int = 60) -> dict:
    """One-off: find receipt and bill emails from the last `days` days that the sync never
    stored, read them for money and match them to transactions. Safe to run again: emails
    already read are skipped."""
    prefs = await settings_for(db, account.user_id)
    ids = await google.list_message_ids(account, f"newer_than:{days}d {OLD_RECEIPTS_QUERY}", OLD_RECEIPTS_LIMIT)
    rows = {r.gmail_id: r for r in (await db.execute(select(EmailMessage).where(and_(
        EmailMessage.account_id == account.id, EmailMessage.gmail_id.in_(ids),
    )))).scalars()}
    read_ids = set((await db.execute(select(MoneyItem.email_id).where(MoneyItem.user_id == account.user_id))).scalars())
    fetched = read = 0
    try:
        for gmail_id in ids[:OLD_RECEIPTS_LIMIT]:
            row = rows.get(gmail_id)
            if row is None:
                if fetched:
                    await asyncio.sleep(FETCH_PAUSE)
                parsed = google.parse_message(await google.get_message(account, gmail_id))
                fetched += 1
                if parsed["is_sent"] or is_excluded(parsed, prefs) or bank_import.bank_sender(parsed["from_addr"] or ""):
                    continue
                # Old mail: kept out of the inbox lists and the triage queue
                row = EmailMessage(user_id=account.user_id, account_id=account.id, done=True,
                                   triaged_at=datetime.utcnow(), priority="low", **parsed)
                db.add(row)
                await db.flush()
            if row.id in read_ids or row.is_sent or row.category == "bank_alert":
                continue
            try:
                item = await money.read_one(db, row)
            except deepseek.LLMError as exc:
                log.warning("couldn't read money from email %s: %s", row.id, exc)
                continue
            read_ids.add(row.id)
            read += 1
            if row.category is None:
                row.category = item.kind if item.kind in money.MONEY_CATEGORIES else "notification"
    except google.RateLimited:
        log.info("Gmail rate limit while reading old receipts for account %s; read %s", account.id, read)
    await db.flush()
    await money.mark_duplicates(db, account.user_id)
    matched = await money.match_receipts(db, account.user_id)
    return {"found": len(ids), "read": read, "matched": matched}
