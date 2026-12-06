"""Google OAuth and the parts of the Gmail API the assistant uses, over plain HTTPS."""
import asyncio
import base64
import re
from datetime import datetime, timedelta
from email.message import EmailMessage as MimeMessage
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from html import unescape
from typing import Optional
from urllib.parse import urlencode
import httpx
from jose import jwt
from app.core import alerts
from app.core.config import settings
from app.core.crypto import decrypt_str, encrypt_str
from app.models.assistant import ConnectedAccount

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
CALENDAR = "https://www.googleapis.com/calendar/v3"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"

SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/gmail.readonly",
    # Drafts and sending. Sending only ever happens after the user approves it.
    "https://www.googleapis.com/auth/gmail.compose",
    # Read events, and add the ones the user approves
    CALENDAR_SCOPE,
]
STATE_MINUTES = 10
BODY_LIMIT = 4000


class GoogleError(RuntimeError):
    pass


class ReconnectNeeded(GoogleError):
    """The refresh token was revoked or expired (testing-mode apps: every 7 days)."""


class CalendarAccessNeeded(GoogleError):
    """The account was connected before calendar access was asked for (or it was unticked)."""


class RateLimited(GoogleError):
    """Gmail asked us to slow down and kept doing so after we waited."""


RETRY_WAITS = (5, 20)  # seconds to wait before each retry after a rate limit


def _rate_limited(res: httpx.Response) -> bool:
    if res.status_code == 429:
        return True
    return res.status_code == 403 and any(
        marker in res.text for marker in ("rateLimitExceeded", "userRateLimitExceeded", "Quota exceeded", "RATE_LIMIT_EXCEEDED")
    )


def google_configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


# --- OAuth ------------------------------------------------------------------

def make_state(user_id: int) -> str:
    exp = datetime.utcnow() + timedelta(minutes=STATE_MINUTES)
    return jwt.encode({"sub": str(user_id), "type": "google_oauth", "exp": exp}, settings.SECRET_KEY, algorithm="HS256")


def read_state(state: str) -> Optional[int]:
    try:
        data = jwt.decode(state, settings.SECRET_KEY, algorithms=["HS256"])
    except jwt.JWTError:
        return None
    if data.get("type") != "google_oauth" or not data.get("sub"):
        return None
    return int(data["sub"])


def authorization_url(user_id: int, login_hint: Optional[str] = None) -> str:
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",  # always return a refresh token
        "include_granted_scopes": "true",
        "state": make_state(user_id),
    }
    if login_hint:
        params["login_hint"] = login_hint
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(code: str) -> dict:
    async with httpx.AsyncClient(timeout=20) as client:
        res = await client.post(TOKEN_URL, data={
            "code": code,
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "redirect_uri": settings.google_redirect_uri,
            "grant_type": "authorization_code",
        })
        if res.status_code != 200:
            raise GoogleError(f"Google refused the sign-in ({res.status_code})")
        tokens = res.json()
        info = await client.get(USERINFO_URL, headers={"Authorization": f"Bearer {tokens['access_token']}"})
        if info.status_code != 200:
            raise GoogleError("Couldn't read the Google account's email address")
    tokens["email"] = info.json().get("email", "").lower()
    return tokens


def store_tokens(account: ConnectedAccount, tokens: dict) -> None:
    account.access_token_enc = encrypt_str(tokens["access_token"])
    if tokens.get("refresh_token"):
        account.refresh_token_enc = encrypt_str(tokens["refresh_token"])
    account.expires_at = datetime.utcnow() + timedelta(seconds=int(tokens.get("expires_in", 3600)) - 60)
    if tokens.get("scope"):
        account.scopes = tokens["scope"].split()


async def access_token(account: ConnectedAccount) -> str:
    """A valid access token, refreshing it when it has expired."""
    if account.access_token_enc and account.expires_at and account.expires_at > datetime.utcnow():
        return decrypt_str(account.access_token_enc)
    if not account.refresh_token_enc:
        raise ReconnectNeeded("Reconnect Gmail to continue")
    async with httpx.AsyncClient(timeout=20) as client:
        res = await client.post(TOKEN_URL, data={
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
            "refresh_token": decrypt_str(account.refresh_token_enc),
            "grant_type": "refresh_token",
        })
    if res.status_code == 400 and res.json().get("error") == "invalid_grant":
        raise ReconnectNeeded("Google access expired. Reconnect Gmail to continue")
    if res.status_code != 200:
        raise GoogleError(f"Couldn't refresh Google access ({res.status_code})")
    store_tokens(account, res.json())
    return decrypt_str(account.access_token_enc)


async def revoke(account: ConnectedAccount) -> None:
    token_enc = account.refresh_token_enc or account.access_token_enc
    if not token_enc:
        return
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(REVOKE_URL, data={"token": decrypt_str(token_enc)})
    except Exception:  # noqa: BLE001 - disconnecting locally still works
        pass


# --- Gmail ------------------------------------------------------------------

async def _gmail(account: ConnectedAccount, method: str, path: str, **kwargs) -> dict:
    token = await access_token(account)
    async with httpx.AsyncClient(timeout=30) as client:
        for wait in (*RETRY_WAITS, None):
            res = await client.request(method, f"{GMAIL}{path}", headers={"Authorization": f"Bearer {token}"}, **kwargs)
            if not _rate_limited(res):
                break
            if wait is None:
                raise RateLimited("Gmail is busy. The rest will come in on the next sync")
            try:
                wait = max(wait, min(60, int(res.headers.get("retry-after", 0))))
            except ValueError:
                pass
            await asyncio.sleep(wait)
    if res.status_code == 401:
        raise ReconnectNeeded("Google access was revoked. Reconnect Gmail to continue")
    if res.status_code >= 400:
        raise GoogleError(f"Gmail error {res.status_code}: {res.text[:200]}")
    return res.json()


async def list_message_ids(account: ConnectedAccount, query: str, limit: int = 100) -> list[str]:
    ids: list[str] = []
    page: Optional[str] = None
    while len(ids) < limit:
        params = {"q": query, "maxResults": min(100, limit - len(ids))}
        if page:
            params["pageToken"] = page
        data = await _gmail(account, "GET", "/messages", params=params)
        ids += [m["id"] for m in data.get("messages", [])]
        page = data.get("nextPageToken")
        if not page:
            break
    return ids


async def get_message(account: ConnectedAccount, gmail_id: str) -> dict:
    return await _gmail(account, "GET", f"/messages/{gmail_id}", params={"format": "full"})


def _decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
    return unescape(re.sub(r"<[^>]+>", " ", html))


def _body_text(payload: dict) -> str:
    plain, html = [], []

    def walk(part: dict):
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            html.append(_decode(data))
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload)
    text = "\n".join(plain) if plain else _html_to_text("\n".join(html))
    # Drop quoted history so the model sees the new message, not the whole thread
    text = re.split(r"\n(?:On .{5,200}wrote:|-----Original Message-----)", text, maxsplit=1)[0]
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(">"))
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", text)).strip()[:BODY_LIMIT]


def alert_text(raw: dict) -> str:
    """Full body text for the bank-alert reader. HTML is preferred because alert tables keep
    their label/value cells apart there (the reader splits them on tabs)."""
    plain, html = [], []

    def walk(part: dict):
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data and mime == "text/plain":
            plain.append(_decode(data))
        elif data and mime == "text/html":
            html.append(_decode(data))
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(raw.get("payload", {}))
    text = alerts.html_to_text("\n".join(html)) if html else ""
    return text if text.strip() else "\n".join(plain)


def parse_message(raw: dict) -> dict:
    """The fields we keep from a Gmail API message (format=full)."""
    headers = {h["name"].lower(): h["value"] for h in raw.get("payload", {}).get("headers", [])}
    from_name, from_addr = parseaddr(headers.get("from", ""))
    _, reply_to = parseaddr(headers.get("reply-to", ""))
    to_addrs = [a.lower() for _, a in getaddresses([headers.get("to", ""), headers.get("cc", "")]) if a]
    try:
        received = datetime.utcfromtimestamp(int(raw["internalDate"]) / 1000)
    except (KeyError, ValueError):
        received = parsedate_to_datetime(headers["date"]).replace(tzinfo=None) if headers.get("date") else datetime.utcnow()
    labels = raw.get("labelIds", [])
    return {
        "gmail_id": raw["id"],
        "thread_id": raw.get("threadId", raw["id"]),
        "message_id_header": headers.get("message-id"),
        "from_addr": from_addr.lower() or None,
        "from_name": (from_name or None) and from_name[:255],
        "reply_to": reply_to.lower() or None,
        "to_addrs": to_addrs[:50],
        "subject": (headers.get("subject") or "")[:500] or None,
        "snippet": unescape(raw.get("snippet", ""))[:500] or None,
        "body_excerpt": _body_text(raw.get("payload", {})) or None,
        "labels": labels,
        "is_sent": "SENT" in labels,
        "received_at": received,
    }


def build_reply(to: str, subject: str, body: str, in_reply_to: Optional[str], references: Optional[str]) -> str:
    msg = MimeMessage()
    msg["To"] = to
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = f"{references} {in_reply_to}".strip() if references else in_reply_to
    msg.set_content(body)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


async def send_message(account: ConnectedAccount, raw: str, thread_id: Optional[str]) -> dict:
    body = {"raw": raw}
    if thread_id:
        body["threadId"] = thread_id
    return await _gmail(account, "POST", "/messages/send", json=body)


# --- Calendar ---------------------------------------------------------------

def has_calendar(account: ConnectedAccount) -> bool:
    return CALENDAR_SCOPE in (account.scopes or [])


async def _calendar(account: ConnectedAccount, method: str, path: str, **kwargs) -> dict:
    if not has_calendar(account):
        raise CalendarAccessNeeded("Reconnect Google to let Finora see your calendar")
    token = await access_token(account)
    async with httpx.AsyncClient(timeout=30) as client:
        res = await client.request(method, f"{CALENDAR}{path}", headers={"Authorization": f"Bearer {token}"}, **kwargs)
    if res.status_code == 401:
        raise ReconnectNeeded("Google access was revoked. Reconnect Google to continue")
    if res.status_code == 403 and ("accessNotConfigured" in res.text or "SERVICE_DISABLED" in res.text):
        raise GoogleError("The Google Calendar API isn't turned on for Finora's Google project yet")
    if res.status_code == 403 and "insufficient" in res.text.lower():
        raise CalendarAccessNeeded("Reconnect Google to let Finora see your calendar")
    if _rate_limited(res):
        raise RateLimited("Google Calendar is busy. Try again in a minute")
    if res.status_code >= 400:
        raise GoogleError(f"Calendar error {res.status_code}: {res.text[:200]}")
    return res.json() if res.content else {}


def _when(value: dict) -> tuple[Optional[datetime], bool]:
    """A Calendar start/end: (aware datetime, all_day). All-day dates come back at midnight UTC."""
    if value.get("dateTime"):
        return datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00")), False
    if value.get("date"):
        return datetime.fromisoformat(value["date"] + "T00:00:00+00:00"), True
    return None, False


def parse_event(raw: dict) -> dict:
    start, all_day = _when(raw.get("start") or {})
    end, _ = _when(raw.get("end") or {})
    me = next((a for a in raw.get("attendees") or [] if a.get("self")), None)
    return {
        "id": raw.get("id"),
        "title": (raw.get("summary") or "(no title)")[:200],
        "start": start,
        "end": end,
        "all_day": all_day,
        "location": (raw.get("location") or "")[:200] or None,
        "description": re.sub(r"\s+", " ", _html_to_text(raw.get("description") or "")).strip()[:500] or None,
        "organizer": ((raw.get("organizer") or {}).get("email") or "").lower() or None,
        "attendees": len(raw.get("attendees") or []),
        "response": me.get("responseStatus") if me else None,  # accepted | declined | tentative | needsAction
        "meet_link": raw.get("hangoutLink"),
        "link": raw.get("htmlLink"),
    }


async def list_events(account: ConnectedAccount, start: datetime, end: datetime, limit: int = 50) -> list[dict]:
    """Events on the primary calendar between two aware datetimes, repeats expanded, in order."""
    data = await _calendar(account, "GET", "/calendars/primary/events", params={
        "timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
        "orderBy": "startTime", "maxResults": str(min(250, limit)),
    })
    events = [parse_event(e) for e in data.get("items", []) if e.get("status") != "cancelled"]
    return [e for e in events if e["start"] is not None]


async def create_event(account: ConnectedAccount, event: dict) -> dict:
    """Add an event to the user's own calendar. No guests are invited."""
    return await _calendar(account, "POST", "/calendars/primary/events", json=event)
