"""Hashing for API keys and callback tokens, and Fernet encryption for refresh tokens."""

import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet

from app.config import settings


def new_token() -> str:
    """A random URL-safe token (32 bytes of entropy)."""
    return secrets.token_urlsafe(32)


def hash_secret(value: str) -> str:
    """SHA-256 hex digest. Only this is stored for API keys and callback tokens."""
    return hashlib.sha256(value.encode()).hexdigest()


def secrets_match(provided: str, expected: str) -> bool:
    """Constant-time comparison."""
    return hmac.compare_digest(provided.encode(), expected.encode())


def _fernet() -> Fernet:
    key = settings.token_encryption_key.get_secret_value()
    if not key:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not set")
    return Fernet(key.encode())


def encrypt(plaintext: str) -> bytes:
    return _fernet().encrypt(plaintext.encode())


def decrypt(ciphertext: bytes) -> str:
    return _fernet().decrypt(ciphertext).decode()
