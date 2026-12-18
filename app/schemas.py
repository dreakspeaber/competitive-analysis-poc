"""Request and response models. Only TokenOut (the login response) carries a secret."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator, model_validator

from app.models import EmailAccountStatus, EmailStatus, JobStatus

Dimension = Literal["pricing", "features", "positioning", "target_customers", "go_to_market"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class MeOut(BaseModel):
    id: uuid.UUID
    name: str
    sender_email: str | None


# --- Auth ---------------------------------------------------------------------


class SignupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    password: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class CustomerOut(BaseModel):
    id: uuid.UUID
    name: str
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    expires_in_seconds: int


# --- Gmail connection ---------------------------------------------------------


class ConnectStartOut(BaseModel):
    authorization_url: str
    expires_in_seconds: int


class EmailAccountOut(BaseModel):
    provider: str
    sender_email: str
    status: EmailAccountStatus
    last_error: str | None
    connected_at: datetime
    updated_at: datetime


# --- Jobs ---------------------------------------------------------------------


class CompanyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    website: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] | None = None

    @field_validator("website")
    @classmethod
    def _website(cls, v: str | None) -> str | None:
        if not v:
            return None
        if any(ch.isspace() for ch in v) or "." not in v:
            raise ValueError("website must look like example.com or https://example.com")
        if "://" in v and not v.lower().startswith(("http://", "https://")):
            raise ValueError("website must be an http(s) address")
        return v


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company: CompanyIn
    competitors: list[CompanyIn] = Field(min_length=2, max_length=2)
    priorities: list[Dimension] = Field(default_factory=list, max_length=5)
    recipient_email: EmailStr | None = None
    send_on_complete: bool = False

    @model_validator(mode="after")
    def _distinct(self) -> "JobCreate":
        names = [self.company.name.lower(), *(c.name.lower() for c in self.competitors)]
        if len(set(names)) != len(names):
            raise ValueError("company and competitor names must be different")
        if self.send_on_complete and not self.recipient_email:
            raise ValueError("send_on_complete needs recipient_email: the address the report is sent to")
        self.priorities = list(dict.fromkeys(self.priorities))
        return self


class EmailOut(BaseModel):
    id: uuid.UUID
    status: EmailStatus
    sender_email: str | None
    recipient_email: str
    gmail_message_id: str | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    sent_at: datetime | None


class JobOut(BaseModel):
    id: uuid.UUID
    status: JobStatus
    request: dict[str, Any]
    recipient_email: str | None
    send_on_complete: bool
    model: str | None
    n8n_execution_id: str | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    has_result: bool
    emails: list[EmailOut] = []


class SendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipient_email: EmailStr | None = None


# --- n8n callbacks (contract: n8n/code/*.js and n8n/build_workflow.mjs) -------


class RunningEvent(BaseModel):
    event: Literal["running"]
    execution_id: str | None = None


class CompletedEvent(BaseModel):
    event: Literal["completed"]
    execution_id: str | None = None
    model: str | None = None
    result: dict[str, Any]


class FailedEvent(BaseModel):
    event: Literal["failed"]
    execution_id: str | None = None
    error_code: Annotated[str, StringConstraints(max_length=50, pattern=r"^[a-z_]+$")] = "workflow_error"
    error_message: Annotated[str, StringConstraints(max_length=1000)] = "workflow failed"


N8nEvent = Annotated[RunningEvent | CompletedEvent | FailedEvent, Field(discriminator="event")]


class ReportResult(BaseModel):
    """The parts of the workflow's result the report needs. Extra keys are kept as they are."""

    model_config = ConfigDict(extra="allow")

    executive_summary: Annotated[str, StringConstraints(min_length=1)]
    profiles: list[dict[str, Any]] = []
    comparison: Annotated[list[dict[str, Any]], Field(min_length=1)]
    differentiators: list[dict[str, Any]] = []
    strengths_weaknesses: list[dict[str, Any]] = []
    opportunities: list[dict[str, Any]] = []
    threats: list[dict[str, Any]] = []
    recommendations: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    limitations: list[str] = []
    meta: dict[str, Any] = {}
