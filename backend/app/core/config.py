import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "SUPER_SECRET_KEY_FINORA_JOURNAL_PRO_2024")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 1 day
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    POSTGRES_SERVER: str = os.getenv("POSTGRES_SERVER", "localhost")
    POSTGRES_USER: str = os.getenv("POSTGRES_USER", "finora")
    POSTGRES_PASSWORD: str = os.getenv("POSTGRES_PASSWORD", "finora")
    POSTGRES_DB: str = os.getenv("POSTGRES_DB", "finora")
    # Comma-separated list, e.g. "https://finora.vercel.app,http://localhost:3000"
    CORS_ORIGINS: str = "http://localhost:3000"
    # Set to true in production (HTTPS). Cross-site cookies (frontend and API on
    # different domains) are only sent by browsers when Secure + SameSite=None.
    COOKIE_SECURE: bool = False
    # Email import: alerts forwarded to <token>@INBOUND_EMAIL_DOMAIN are delivered by
    # an email worker to /api/v1/inbound/email with this shared secret. Both unset = off.
    INBOUND_EMAIL_DOMAIN: str = ""
    INBOUND_EMAIL_SECRET: str = ""
    # Assistant: background jobs run through Redis (arq). Unset = jobs are not queued.
    REDIS_URL: str = ""
    # Fernet key(s) for tokens of connected accounts (Gmail, calendar...). Comma-separated:
    # the first encrypts, all decrypt, so keys can be rotated. Generate one with
    # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    TOKEN_ENCRYPTION_KEY: str = ""
    # Gmail connection (Google OAuth web client). Unset = "Connect Gmail" is off.
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    # Defaults to <PUBLIC_API_URL>/api/v1/assistant/google/callback
    GOOGLE_REDIRECT_URI: str = ""
    # Where this API is reachable from browsers, e.g. https://finora-api.kleelab.com
    PUBLIC_API_URL: str = "http://localhost:8000"
    # Where to send the browser back after connecting; defaults to the first CORS origin
    FRONTEND_URL: str = ""
    # DeepSeek (OpenAI-compatible). Unset = no summaries, triage or drafts.
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com"
    DEEPSEEK_FAST_MODEL: str = "deepseek-flash"    # triage, summaries, briefing
    DEEPSEEK_SMART_MODEL: str = "deepseek-v4-pro"  # reply drafts
    # Web push (reminders on the phone or desktop while Finora is closed). Generate the pair with
    # python scripts/vapid_keys.py. Both unset = push is off and reminders only show in the app.
    VAPID_PUBLIC_KEY: str = ""
    VAPID_PRIVATE_KEY: str = ""
    # Who push services can contact about this sender: a mailto: or https: URL. Defaults to FRONTEND_URL.
    VAPID_SUBJECT: str = ""

    @property
    def google_redirect_uri(self) -> str:
        return self.GOOGLE_REDIRECT_URI or f"{self.PUBLIC_API_URL.rstrip('/')}{self.API_V1_STR}/assistant/google/callback"

    @property
    def frontend_url(self) -> str:
        if self.FRONTEND_URL:
            return self.FRONTEND_URL.rstrip("/")
        origins = self.cors_origin_list
        return origins[0] if origins else "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @staticmethod
    def _normalize_database_url(url: str) -> str:
        if url.startswith("postgresql://"):
            url = "postgresql+asyncpg://" + url.removeprefix("postgresql://")
        url = url.replace("sslmode=require", "ssl=require")
        url = url.replace("channel_binding=require&", "").replace("&channel_binding=require", "")
        return url

    @property
    def DATABASE_URL(self) -> str:
        url = os.getenv("DATABASE_URL")
        if url:
            return self._normalize_database_url(url.strip())
        return (
            f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}"
            f"@{self.POSTGRES_SERVER}/{self.POSTGRES_DB}"
        )

settings = Settings()
