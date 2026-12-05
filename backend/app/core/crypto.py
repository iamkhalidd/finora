"""Encryption for secrets we keep on behalf of users, such as OAuth tokens.

Tokens are encrypted with Fernet (AES-128-CBC + HMAC). TOKEN_ENCRYPTION_KEY may hold
several comma-separated keys: the first one encrypts, any of them decrypts, so a key
can be rotated by putting the new one first and re-encrypting at leisure.
"""
from functools import lru_cache
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from app.core.config import settings


class EncryptionNotConfigured(RuntimeError):
    pass


@lru_cache
def _fernet(keys: str) -> MultiFernet:
    parts = [k.strip() for k in keys.split(",") if k.strip()]
    if not parts:
        raise EncryptionNotConfigured("TOKEN_ENCRYPTION_KEY is not set")
    return MultiFernet([Fernet(k.encode()) for k in parts])


def encryption_configured() -> bool:
    try:
        _fernet(settings.TOKEN_ENCRYPTION_KEY)
        return True
    except (EncryptionNotConfigured, ValueError):
        return False


def encrypt_str(value: str) -> str:
    return _fernet(settings.TOKEN_ENCRYPTION_KEY).encrypt(value.encode()).decode()


def decrypt_str(token: str) -> str:
    try:
        return _fernet(settings.TOKEN_ENCRYPTION_KEY).decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Stored secret could not be decrypted with the configured keys") from exc
