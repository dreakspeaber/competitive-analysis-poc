"""Fails what got stuck: jobs n8n never finished, and emails a crash left pending.

A job is stale once it has gone `stale_job_minutes` since it started (or was queued) without a
terminal callback. The n8n workflow times out at 8 minutes, before the default 10.
"""

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_
from sqlmodel import Session, select

from app.config import settings
from app.db import engine
from app.models import AuthToken, Email, EmailStatus, Job, JobStatus, OAuthState, utcnow

log = logging.getLogger(__name__)


def run_once(session: Session, now: datetime | None = None) -> dict[str, int]:
    now = now or utcnow()
    cutoff = now - timedelta(minutes=settings.stale_job_minutes)

    stale_jobs = session.exec(
        select(Job).where(
            Job.status.in_([JobStatus.queued, JobStatus.running]),
            func.coalesce(Job.started_at, Job.created_at) < cutoff,
        )
    ).all()
    for job in stale_jobs:
        job.status = JobStatus.failed
        job.error_code = "timeout"
        job.error_message = f"No result from n8n within {settings.stale_job_minutes} minutes"
        job.finished_at = now
        job.callback_token_hash = None
        session.add(job)

    stuck_emails = session.exec(
        select(Email).where(Email.status == EmailStatus.pending, Email.created_at < cutoff)
    ).all()
    for email in stuck_emails:
        # Not retried: Gmail may have sent it before the crash, and a duplicate is worse than a manual resend.
        email.status = EmailStatus.failed
        email.error_code = "interrupted"
        email.error_message = "Sending was interrupted. Use POST /jobs/{id}/send to try again."
        session.add(email)

    states = session.execute(
        delete(OAuthState).where(or_(OAuthState.expires_at < now - timedelta(days=1), OAuthState.used_at.is_not(None)))
    )
    # Expired or logged-out tokens can never authenticate again; keep them a day for the record, then drop them.
    tokens = session.execute(
        delete(AuthToken).where(
            or_(AuthToken.expires_at < now - timedelta(days=1), AuthToken.revoked_at < now - timedelta(days=1))
        )
    )
    session.commit()
    counts = {
        "jobs_timed_out": len(stale_jobs),
        "emails_interrupted": len(stuck_emails),
        "oauth_states_deleted": states.rowcount,
        "auth_tokens_deleted": tokens.rowcount,
    }
    if stale_jobs or stuck_emails:
        log.warning("Watchdog: %s", counts)
    return counts


def _run_in_new_session() -> dict[str, int]:
    with Session(engine) as session:
        return run_once(session)


async def loop() -> None:
    while True:
        try:
            await asyncio.to_thread(_run_in_new_session)
        except Exception:
            log.exception("Watchdog pass failed")
        await asyncio.sleep(settings.watchdog_interval_seconds)
