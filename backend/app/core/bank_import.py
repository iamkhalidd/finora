"""Turn bank alert emails into transactions waiting for review ("To review").

Alerts reach this from three places: the forwarding address (email worker), text the
user pastes, and the connected Gmail account during sync. Nothing becomes a real
transaction until the user approves it.
"""
import hashlib
from typing import Optional
from sqlalchemy import and_, desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core import alerts
from app.models.email_import import ImportedTransaction
from app.models.transaction import Transaction


async def suggest_category(db: AsyncSession, user_id: int, tx_type: str, key: Optional[str],
                           description: Optional[str]) -> Optional[str]:
    """What did the user pick last time for this merchant? Fall back to keywords."""
    if key:
        res = await db.execute(
            select(Transaction.category)
            .join(ImportedTransaction, ImportedTransaction.transaction_id == Transaction.id)
            .where(and_(
                ImportedTransaction.user_id == user_id,
                ImportedTransaction.merchant_key == key,
                ImportedTransaction.type == tx_type,
            ))
            .order_by(desc(ImportedTransaction.id))
            .limit(1)
        )
        previous = res.scalar_one_or_none()
        if previous:
            return previous
    return alerts.keyword_category(tx_type, description)


async def store_alert(
    db: AsyncSession, user_id: int, email: alerts.EmailMessage, source: str, keep_unreadable: bool = True,
) -> tuple[Optional[ImportedTransaction], bool]:
    """Returns (item, duplicate). item is None when the email isn't a transaction alert.
    With keep_unreadable=False, emails that only look like alerts are ignored instead of
    being kept as "Couldn't read" (used for Gmail, where every bank email passes by)."""
    parsed = alerts.parse_alert(email.subject, email.text, email.sender, email.date)
    if parsed is None:
        if not keep_unreadable or not alerts.looks_like_alert(email.subject, email.text):
            return None, False
        key = hashlib.sha256(f"raw|{email.subject}|{email.text[:2000]}".encode()).hexdigest()
        item = ImportedTransaction(
            user_id=user_id, status="unreadable", source=source, subject=email.subject[:300],
            raw_excerpt=email.text[:2000], dedupe_key=key, bank=alerts.detect_bank(email.sender, email.text),
            occurred_at=email.date,
        )
    else:
        key = alerts.dedupe_key(parsed)
        mkey = alerts.merchant_key(parsed.description)
        item = ImportedTransaction(
            user_id=user_id, status="pending", source=source, amount=parsed.amount, type=parsed.type,
            description=parsed.description, bank=parsed.bank, reference=parsed.reference,
            occurred_at=parsed.occurred_at or alerts.wat_now(), merchant_key=mkey,
            suggested_category=await suggest_category(db, user_id, parsed.type, mkey, parsed.description),
            subject=email.subject[:300], dedupe_key=key,
        )

    existing = await db.execute(
        select(ImportedTransaction).where(and_(ImportedTransaction.user_id == user_id, ImportedTransaction.dedupe_key == key))
    )
    if (found := existing.scalar_one_or_none()) is not None:
        return found, True
    db.add(item)
    await db.flush()
    await db.refresh(item)
    return item, False


# Used when a transaction is added before the user has picked a category
FALLBACK_CATEGORY = {"expense": "Others", "income": "Other Income"}


async def record(db: AsyncSession, item: ImportedTransaction) -> Transaction:
    """Add a waiting alert to the transactions now. The category is the suggestion, or
    Others / Other Income for the user to change later."""
    tx = Transaction(
        user_id=item.user_id, amount=item.amount, type=item.type,
        category=item.suggested_category or FALLBACK_CATEGORY.get(item.type, "Others"),
        notes=(item.description or "")[:200] or None, date=item.occurred_at or alerts.wat_now(),
    )
    db.add(tx)
    await db.flush()
    item.status, item.transaction_id = "approved", tx.id
    return tx


def bank_sender(sender: str) -> Optional[str]:
    """The bank's name when the email comes straight from a known bank domain."""
    domain = (sender or "").lower().rsplit("@", 1)[-1]
    for d, name in alerts.BANK_DOMAINS.items():
        if domain == d or domain.endswith("." + d):
            return name
    return None
