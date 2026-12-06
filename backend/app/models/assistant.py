from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, Boolean, Date, DateTime, Float, ForeignKey, UniqueConstraint, JSON
from app.db.base_class import Base


class ConnectedAccount(Base):
    """An outside account the assistant may use (e.g. Gmail). Tokens are stored encrypted."""
    __tablename__ = "connected_accounts"
    __table_args__ = (UniqueConstraint("user_id", "provider", "account_email", name="uq_connected_account"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    provider = Column(String(32), nullable=False)            # google | ...
    account_email = Column(String(255), nullable=False)
    scopes = Column(JSON, nullable=False, default=list)
    access_token_enc = Column(Text, nullable=True)
    refresh_token_enc = Column(Text, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    status = Column(String(16), nullable=False, default="active")  # active | error | revoked
    last_sync_at = Column(DateTime, nullable=True)
    last_error = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class EmailMessage(Base):
    """A synced email with the assistant's triage. Only a trimmed plain-text excerpt is kept."""
    __tablename__ = "assistant_emails"
    __table_args__ = (UniqueConstraint("account_id", "gmail_id", name="uq_assistant_email"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    account_id = Column(Integer, ForeignKey("connected_accounts.id", ondelete="CASCADE"), index=True, nullable=False)
    gmail_id = Column(String(64), nullable=False)
    thread_id = Column(String(64), index=True, nullable=False)
    message_id_header = Column(String(500), nullable=True)   # RFC 822 Message-ID, for replies
    from_addr = Column(String(255), nullable=True)
    from_name = Column(String(255), nullable=True)
    reply_to = Column(String(255), nullable=True)
    to_addrs = Column(JSON, nullable=False, default=list)
    subject = Column(String(500), nullable=True)
    snippet = Column(String(500), nullable=True)
    body_excerpt = Column(Text, nullable=True)
    labels = Column(JSON, nullable=False, default=list)
    is_sent = Column(Boolean, nullable=False, default=False)  # written by the user
    received_at = Column(DateTime, nullable=False, index=True)
    # Triage, filled in by the model
    category = Column(String(24), nullable=True)   # needs_reply | fyi | newsletter | receipt | notification | other
    priority = Column(String(8), nullable=True)    # high | normal | low
    needs_reply = Column(Boolean, nullable=False, default=False)
    summary = Column(String(500), nullable=True)
    triaged_at = Column(DateTime, nullable=True)
    done = Column(Boolean, nullable=False, default=False)  # user handled or dismissed it
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class AssistantBriefing(Base):
    __tablename__ = "assistant_briefings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    local_date = Column(String(10), nullable=False)   # YYYY-MM-DD in the user's time zone
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class AssistantSettings(Base):
    __tablename__ = "assistant_settings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    enabled = Column(Boolean, nullable=False, default=False)
    timezone = Column(String(64), nullable=False, default="Africa/Lagos")
    briefing_time = Column(String(5), nullable=False, default="06:00")      # HH:MM, local
    quiet_hours_start = Column(String(5), nullable=True)                   # HH:MM, local
    quiet_hours_end = Column(String(5), nullable=True)
    # Mail from these senders / with these labels is never read or sent to the model
    excluded_senders = Column(JSON, nullable=False, default=list)
    excluded_labels = Column(JSON, nullable=False, default=list)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class AssistantAction(Base):
    """Everything the assistant does or wants to do. Actions with outside effects
    (sending mail, creating events, deleting) wait here for the user's approval."""
    __tablename__ = "assistant_actions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    kind = Column(String(48), nullable=False)          # e.g. email.send, calendar.create, note
    summary = Column(String(300), nullable=False)      # one line the user reads
    status = Column(String(16), nullable=False, default="proposed")  # proposed | approved | rejected | executed | failed
    requires_approval = Column(Boolean, nullable=False, default=True)
    payload = Column(JSON, nullable=False, default=dict)
    result = Column(JSON, nullable=True)
    error = Column(String(500), nullable=True)
    source = Column(String(32), nullable=False, default="assistant")  # assistant | user | system
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    decided_at = Column(DateTime, nullable=True)
    executed_at = Column(DateTime, nullable=True)


class AssistantChat(Base):
    """A conversation with the assistant."""
    __tablename__ = "assistant_chats"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    title = Column(String(120), nullable=False, default="New chat")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class AssistantChatMessage(Base):
    """One message in a chat, stored in the model's own format so the history can be replayed.
    role: user | assistant | tool. Assistant messages may carry tool_calls; tool messages
    carry the tool's result (content) and, when the tool proposed an action, its id."""
    __tablename__ = "assistant_chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    chat_id = Column(Integer, ForeignKey("assistant_chats.id", ondelete="CASCADE"), index=True, nullable=False)
    role = Column(String(16), nullable=False)
    content = Column(Text, nullable=False, default="")
    tool_calls = Column(JSON, nullable=True)
    tool_call_id = Column(String(64), nullable=True)
    tool_name = Column(String(48), nullable=True)
    action_id = Column(Integer, ForeignKey("assistant_actions.id", ondelete="SET NULL"), nullable=True)
    is_error = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class MoneyItem(Base):
    """Money read from an email: a receipt (paid), a bill (to pay) or a renewal notice.
    Receipts are matched to the bank transaction they belong to; recurring ones are
    the user's subscriptions."""
    __tablename__ = "assistant_money_items"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    email_id = Column(Integer, ForeignKey("assistant_emails.id", ondelete="CASCADE"), unique=True, nullable=False)
    kind = Column(String(16), nullable=False)               # receipt | bill | none (email had no money in it)
    merchant = Column(String(120), nullable=True)
    amount = Column(Float, nullable=True)
    currency = Column(String(8), nullable=True)
    items = Column(String(300), nullable=True)              # what was bought / what the bill is for
    paid_on = Column(Date, nullable=True)
    due_on = Column(Date, nullable=True)                    # bills: when payment is due
    recurring = Column(String(8), nullable=True)            # weekly | monthly | yearly
    renews_on = Column(Date, nullable=True)                 # next charge, when the email says so
    transaction_id = Column(Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True)
    status = Column(String(12), nullable=False, default="open")  # open | matched | dismissed | duplicate
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class Task(Base):
    """Something the user has to do: added by them, through the chat, or pulled from an email."""
    __tablename__ = "assistant_tasks"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    title = Column(String(200), nullable=False)
    notes = Column(String(500), nullable=True)
    due_on = Column(Date, nullable=True)                    # local date
    remind_at = Column(DateTime, nullable=True)             # UTC
    reminded_at = Column(DateTime, nullable=True)           # when the reminder went out
    status = Column(String(12), nullable=False, default="open")  # open | done | dismissed
    source = Column(String(12), nullable=False, default="user")  # user | chat | email
    email_id = Column(Integer, ForeignKey("assistant_emails.id", ondelete="SET NULL"), unique=True, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    done_at = Column(DateTime, nullable=True)


class PushSubscription(Base):
    """A browser (phone or computer) that agreed to get push notifications."""
    __tablename__ = "assistant_push_subscriptions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    endpoint = Column(String(1000), unique=True, nullable=False)
    p256dh = Column(String(200), nullable=False)
    auth = Column(String(100), nullable=False)
    user_agent = Column(String(300), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_used_at = Column(DateTime, nullable=True)
