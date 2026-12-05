from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, ForeignKey, UniqueConstraint, JSON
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
