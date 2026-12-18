"""Job lifecycle: create and trigger n8n, then apply the running/completed/failed callbacks.

queued --(running)--> running --(completed)--> completed
   \\                      \\----(failed)-----> failed
    \\--(trigger error, failed, watchdog timeout)--> failed
"""

import uuid
from datetime import timedelta

from sqlmodel import Session, select

from app.config import settings
from app.crypto import hash_secret, new_token
from app.models import Customer, Job, JobStatus, utcnow
from app.schemas import CompletedEvent, FailedEvent, JobCreate, ReportResult, RunningEvent
from app.services import n8n

TERMINAL = {JobStatus.completed, JobStatus.failed}


class EventRejected(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def create_job(session: Session, customer: Customer, data: JobCreate, recipient: str | None) -> Job:
    token = new_token()
    job = Job(
        customer_id=customer.id,
        request=data.model_dump(mode="json", include={"company", "competitors", "priorities", "currency"}),
        recipient_email=recipient,
        send_on_complete=data.send_on_complete,
        callback_token_hash=hash_secret(token),
        callback_token_expires_at=utcnow() + timedelta(minutes=settings.callback_token_ttl_minutes),
    )
    session.add(job)
    session.commit()
    session.refresh(job)

    try:
        execution_id = n8n.trigger(job.id, job.request, token)
    except n8n.N8nTriggerError as err:
        session.refresh(job)
        _fail(job, err.code, err.message)
        session.add(job)
        session.commit()
        session.refresh(job)
        return job

    # n8n may already have called back "running" (or even finished) while we waited for its 202.
    session.refresh(job)
    if execution_id and not job.n8n_execution_id:
        job.n8n_execution_id = execution_id
        session.add(job)
        session.commit()
        session.refresh(job)
    return job


def list_jobs(session: Session, customer_id: uuid.UUID, limit: int = 50) -> list[Job]:
    return list(session.exec(
        select(Job).where(Job.customer_id == customer_id).order_by(Job.created_at.desc()).limit(limit)
    ))


def get_job(session: Session, customer_id: uuid.UUID, job_id: uuid.UUID) -> Job | None:
    """A job only if it belongs to this customer: another customer's job looks the same as a missing one."""
    job = session.get(Job, job_id)
    return job if job and job.customer_id == customer_id else None


def _fail(job: Job, code: str, message: str) -> None:
    job.status = JobStatus.failed
    job.error_code = code
    job.error_message = message[:1000]
    job.finished_at = utcnow()
    job.callback_token_hash = None  # no callback can change a finished job


def apply_event(session: Session, job: Job, event: RunningEvent | CompletedEvent | FailedEvent) -> Job:
    """Apply one callback. Repeats are harmless; anything after a terminal state is refused."""
    if job.status in TERMINAL:
        raise EventRejected(409, f"Job is already {job.status.value}")
    if event.execution_id and not job.n8n_execution_id:
        job.n8n_execution_id = event.execution_id

    if isinstance(event, RunningEvent):
        if job.status == JobStatus.queued:
            job.status = JobStatus.running
            job.started_at = utcnow()
    elif isinstance(event, CompletedEvent):
        try:
            result = ReportResult.model_validate(event.result)
        except ValueError as err:
            _fail(job, "invalid_result", f"The workflow's result did not match the report shape: {str(err)[:400]}")
        else:
            job.status = JobStatus.completed
            job.result = result.model_dump(mode="json")
            job.model = event.model or (event.result.get("meta") or {}).get("model")
            job.started_at = job.started_at or utcnow()
            job.finished_at = utcnow()
            job.callback_token_hash = None
    else:
        _fail(job, event.error_code, event.error_message)

    session.add(job)
    session.commit()
    session.refresh(job)
    return job
