"""Callbacks from n8n. Two checks: the shared X-N8N-Secret (it is our n8n) and the job's own X-Callback-Token."""

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, status

from app.config import settings
from app.crypto import hash_secret, secrets_match
from app.db import SessionDep
from app.models import Job, JobStatus, as_utc, utcnow
from app.schemas import N8nEvent
from app.services import jobs as job_service
from app.services import mailer

router = APIRouter(prefix="/internal/n8n", tags=["internal"], include_in_schema=False)


@router.post("/jobs/{job_id}/events")
def job_event(
    job_id: uuid.UUID,
    event: N8nEvent,
    session: SessionDep,
    background: BackgroundTasks,
    x_n8n_secret: Annotated[str | None, Header()] = None,
    x_callback_token: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    expected = settings.n8n_callback_secret.get_secret_value()
    if not expected or not x_n8n_secret or not secrets_match(x_n8n_secret, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad callback secret")

    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown job")
    if job.status in job_service.TERMINAL:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Job is already {job.status.value}")
    if not x_callback_token or not job.callback_token_hash or not secrets_match(hash_secret(x_callback_token), job.callback_token_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad callback token")
    if job.callback_token_expires_at and as_utc(job.callback_token_expires_at) < utcnow():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Callback token expired")

    try:
        job = job_service.apply_event(session, job, event)
    except job_service.EventRejected as err:
        raise HTTPException(err.status_code, err.message) from None

    if job.status == JobStatus.completed and job.send_on_complete:
        background.add_task(mailer.send_report_in_background, job.id)
    return {"status": job.status.value}
