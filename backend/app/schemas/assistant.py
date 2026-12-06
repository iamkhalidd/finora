import re
from datetime import date, datetime
from typing import Any, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, Field, field_validator

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _check_time(v: Optional[str]) -> Optional[str]:
    if v in (None, ""):
        return None
    if not _HHMM.match(v):
        raise ValueError("Use 24-hour HH:MM, e.g. 06:30")
    return v


class AssistantSettingsOut(BaseModel):
    enabled: bool
    timezone: str
    briefing_time: str
    quiet_hours_start: Optional[str]
    quiet_hours_end: Optional[str]
    excluded_senders: List[str]
    excluded_labels: List[str]

    class Config:
        from_attributes = True


class AssistantSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    timezone: Optional[str] = None
    briefing_time: Optional[str] = None
    quiet_hours_start: Optional[str] = None
    quiet_hours_end: Optional[str] = None
    excluded_senders: Optional[List[str]] = Field(default=None, max_length=200)
    excluded_labels: Optional[List[str]] = Field(default=None, max_length=100)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v is None:
            return v
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown time zone")
        return v

    @field_validator("briefing_time")
    @classmethod
    def _briefing(cls, v):
        if v is None:
            return v
        if not _check_time(v):
            raise ValueError("Briefing time is required")
        return v

    @field_validator("quiet_hours_start", "quiet_hours_end")
    @classmethod
    def _quiet(cls, v):
        return _check_time(v)

    @field_validator("excluded_senders", "excluded_labels")
    @classmethod
    def _clean_list(cls, v):
        if v is None:
            return v
        out: list[str] = []
        for item in v:
            item = item.strip().lower()[:255]
            if item and item not in out:
                out.append(item)
        return out


class AssistantActionOut(BaseModel):
    id: int
    kind: str
    summary: str
    status: str
    requires_approval: bool
    payload: dict[str, Any]
    result: Optional[dict[str, Any]]
    error: Optional[str]
    source: str
    created_at: datetime
    decided_at: Optional[datetime]
    executed_at: Optional[datetime]

    class Config:
        from_attributes = True


class ConnectedAccountOut(BaseModel):
    id: int
    provider: str
    account_email: str
    scopes: List[str]
    status: str
    last_sync_at: Optional[datetime]
    last_error: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class AssistantStatus(BaseModel):
    queue_configured: bool
    worker_last_seen: Optional[datetime]
    worker_online: bool
    encryption_configured: bool
    gmail_configured: bool
    ai_configured: bool


class EmailOut(BaseModel):
    id: int
    account_id: int
    thread_id: str
    from_addr: Optional[str]
    from_name: Optional[str]
    subject: Optional[str]
    snippet: Optional[str]
    received_at: datetime
    category: Optional[str]
    priority: Optional[str]
    needs_reply: bool
    summary: Optional[str]
    done: bool

    class Config:
        from_attributes = True


class FollowUpOut(BaseModel):
    email_id: int
    thread_id: str
    subject: str
    to: str
    sent_at: datetime
    days: int


class BriefingOut(BaseModel):
    id: int
    local_date: str
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class DraftRequest(BaseModel):
    instructions: Optional[str] = Field(default=None, max_length=500)


class ActionEdit(BaseModel):
    body: str = Field(min_length=1, max_length=20000)


class SyncResult(BaseModel):
    queued: bool
    new: int = 0
    triaged: int = 0
    transactions: int = 0  # bank alerts put in Transactions
    receipts_matched: int = 0  # receipts that filled in a transaction
    error: Optional[str] = None


class ChatSummaryOut(BaseModel):
    id: int
    title: str
    updated_at: datetime

    class Config:
        from_attributes = True


class ChatItemOut(BaseModel):
    id: int
    role: str  # user | assistant | action
    content: str
    is_error: bool
    action: Optional[AssistantActionOut]
    created_at: datetime


class ChatOut(BaseModel):
    id: int
    title: str
    updated_at: datetime
    messages: List[ChatItemOut]


class ChatMessageIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class MoneyItemOut(BaseModel):
    id: int
    kind: str                      # receipt | bill
    merchant: Optional[str] = None
    amount: Optional[float] = None
    currency: str = "NGN"
    items: Optional[str] = None
    paid_on: Optional[date] = None
    due_on: Optional[date] = None
    recurring: Optional[str] = None  # weekly | monthly | yearly
    transaction_id: Optional[int] = None
    status: str
    email_id: int


class SubscriptionOut(MoneyItemOut):
    next_charge: Optional[date] = None
    per_month: float = 0


class UpcomingOut(MoneyItemOut):
    when: date
    what: str                      # bill | renewal


class MoneyOverview(BaseModel):
    upcoming: List[UpcomingOut]
    subscriptions: List[SubscriptionOut]
    monthly_total: float           # naira subscriptions, per month
    receipts: List[MoneyItemOut]


class CalendarEventOut(BaseModel):
    title: str
    start: datetime                 # local time
    end: Optional[datetime] = None
    all_day: bool = False
    location: Optional[str] = None
    attendees: int = 0
    meet_link: Optional[str] = None
    link: Optional[str] = None


class CalendarDayOut(BaseModel):
    date: date
    events: List[CalendarEventOut]


class CalendarOut(BaseModel):
    # ready | needs_access (connected before calendar was asked for) | no_account | error
    status: str
    message: Optional[str] = None
    days: List[CalendarDayOut] = []


class TaskOut(BaseModel):
    id: int
    title: str
    notes: Optional[str] = None
    due_on: Optional[date] = None
    remind_at: Optional[str] = None   # local "YYYY-MM-DDTHH:MM", no zone
    status: str
    source: str
    overdue: bool = False
    email_id: Optional[int] = None
    email_subject: Optional[str] = None
    email_from: Optional[str] = None
    done_at: Optional[datetime] = None


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=500)
    due_on: Optional[date] = None
    remind_time: Optional[str] = None  # HH:MM local, on the due date (today when there is none)

    @field_validator("remind_time")
    @classmethod
    def _time(cls, v: Optional[str]) -> Optional[str]:
        return _check_time(v)


class TaskUpdate(BaseModel):
    """Only the fields sent are changed; send null to clear a date or reminder."""
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=500)
    due_on: Optional[date] = None
    remind_time: Optional[str] = None
    status: Optional[str] = None

    @field_validator("remind_time")
    @classmethod
    def _time(cls, v: Optional[str]) -> Optional[str]:
        return _check_time(v)


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=1000)
    keys: PushKeys


class PushEndpointIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=1000)


class PushStatus(BaseModel):
    configured: bool
    public_key: Optional[str] = None
    devices: int = 0


class PushTestResult(BaseModel):
    sent: int
