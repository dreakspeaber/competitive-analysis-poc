"""Database tables. All timestamps are timezone-aware UTC."""

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from sqlalchemy import JSON, Column, LargeBinary
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    """SQLite hands datetimes back without a zone; they were stored as UTC."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


class JobStatus(str, Enum):
    queued = "queued"
    running = "running"
    completed = "completed"
    failed = "failed"


class EmailStatus(str, Enum):
    pending = "pending"
    sent = "sent"
    failed = "failed"


class EmailAccountStatus(str, Enum):
    active = "active"
    revoked = "revoked"
    error = "error"


class Customer(SQLModel, table=True):
    __tablename__ = "customers"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(unique=True)
    api_key_hash: str = Field(unique=True, index=True)
    created_at: datetime = Field(default_factory=utcnow)


class User(SQLModel, table=True):
    """A person who signs in. Each user belongs to one customer, whose jobs and Gmail account they use."""

    __tablename__ = "users"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    customer_id: uuid.UUID = Field(foreign_key="customers.id", index=True)
    email: str = Field(unique=True, index=True)  # stored lower-case
    password_hash: str
    created_at: datetime = Field(default_factory=utcnow)


class AuthToken(SQLModel, table=True):
    """A bearer token from login. Only its hash is stored; logout sets revoked_at."""

    __tablename__ = "auth_tokens"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    token_hash: str = Field(unique=True, index=True)
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime = Field(index=True)
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None


class EmailAccount(SQLModel, table=True):
    __tablename__ = "email_accounts"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    customer_id: uuid.UUID = Field(foreign_key="customers.id", unique=True, index=True)
    provider: str = "gmail"
    sender_email: str = Field(index=True)
    refresh_token_enc: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    scopes: str = ""
    status: EmailAccountStatus = EmailAccountStatus.active
    last_error: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class OAuthState(SQLModel, table=True):
    __tablename__ = "oauth_states"

    state: str = Field(primary_key=True)
    customer_id: uuid.UUID = Field(foreign_key="customers.id", index=True)
    code_verifier: str  # PKCE verifier, sent with the code exchange
    expires_at: datetime
    used_at: datetime | None = None


class Job(SQLModel, table=True):
    __tablename__ = "jobs"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    customer_id: uuid.UUID = Field(foreign_key="customers.id", index=True)
    status: JobStatus = Field(default=JobStatus.queued, index=True)
    request: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    recipient_email: str | None = None
    send_on_complete: bool = False
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    model: str | None = None
    callback_token_hash: str | None = None
    callback_token_expires_at: datetime | None = None
    n8n_execution_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utcnow, index=True)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class Email(SQLModel, table=True):
    __tablename__ = "emails"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    job_id: uuid.UUID = Field(foreign_key="jobs.id", index=True)
    customer_id: uuid.UUID = Field(foreign_key="customers.id", index=True)
    email_account_id: uuid.UUID | None = Field(default=None, foreign_key="email_accounts.id")
    sender_email: str | None = None
    recipient_email: str
    status: EmailStatus = EmailStatus.pending
    gmail_message_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    sent_at: datetime | None = None
