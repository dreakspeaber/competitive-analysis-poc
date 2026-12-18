"""Emailing a completed job's report from the customer's own Gmail account, with an `emails` row per attempt."""

import logging
import uuid

from sqlmodel import Session, select

from app.crud.email_accounts import get_active_email_account, mark_account
from app.crypto import decrypt
from app.db import engine
from app.models import Email, EmailAccountStatus, EmailStatus, Job, JobStatus, utcnow
from app.services import gmail, google_oauth, reports
from app.services.google_oauth import GoogleAuthRevoked, GoogleOAuthError

log = logging.getLogger(__name__)


RECIPIENT_IS_SENDER = "The recipient must be a different address from the connected Gmail sender"


class SendNotAllowed(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def same_address(a: str, b: str) -> bool:
    return a.strip().lower() == b.strip().lower()


def pending_email(session: Session, job_id: uuid.UUID) -> Email | None:
    return session.exec(select(Email).where(Email.job_id == job_id, Email.status == EmailStatus.pending)).first()


def send_report(session: Session, job: Job, recipient: str | None = None) -> Email:
    """Send the report for a completed job. Always returns the `emails` row, sent or failed."""
    if job.status != JobStatus.completed or not job.result:
        raise SendNotAllowed("job_not_completed", "Only a completed job's report can be sent")
    if pending_email(session, job.id):
        raise SendNotAllowed("send_in_progress", "This report is already being sent")

    account = get_active_email_account(session, job.customer_id)
    recipient = recipient or job.recipient_email
    if not recipient:
        raise SendNotAllowed("no_recipient", "Give recipient_email: the address the report is sent to", 422)
    if account and same_address(recipient, account.sender_email):
        raise SendNotAllowed("recipient_is_sender", RECIPIENT_IS_SENDER, 422)
    email = Email(
        job_id=job.id,
        customer_id=job.customer_id,
        email_account_id=account.id if account else None,
        sender_email=account.sender_email if account else None,
        recipient_email=recipient,
    )
    session.add(email)
    session.commit()
    session.refresh(email)

    if account is None:
        return _finish(session, email, "gmail_not_connected", "Connect a Gmail account first")

    try:
        access_token = google_oauth.refresh_access_token(decrypt(account.refresh_token_enc))
        raw = gmail.build_message(
            account.sender_email, email.recipient_email, reports.subject(job), reports.render_text(job), reports.render_html(job)
        )
        email.gmail_message_id = gmail.send(access_token, raw)
    except GoogleOAuthError as err:
        if isinstance(err, GoogleAuthRevoked) or err.code == "gmail_auth_revoked":
            mark_account(session, account, EmailAccountStatus.revoked, err.message)
        elif err.code in ("gmail_forbidden",):
            mark_account(session, account, EmailAccountStatus.error, err.message)
        return _finish(session, email, err.code, err.message)
    except Exception as err:  # never leave a row pending because of a bug
        log.exception("Sending report for job %s failed", job.id)
        return _finish(session, email, "send_error", type(err).__name__)

    email.status = EmailStatus.sent
    email.sent_at = utcnow()
    session.add(email)
    session.commit()
    session.refresh(email)
    return email


def _finish(session: Session, email: Email, code: str, message: str) -> Email:
    email.status = EmailStatus.failed
    email.error_code = code
    email.error_message = message[:500]
    session.add(email)
    session.commit()
    session.refresh(email)
    return email


def send_report_in_background(job_id: uuid.UUID) -> None:
    """For send_on_complete: runs after the n8n callback has been answered, in its own session."""
    with Session(engine) as session:
        job = session.get(Job, job_id)
        if job is None:
            return
        already = session.exec(select(Email).where(Email.job_id == job_id)).first()
        if already:  # a repeated "completed" callback must not email twice
            return
        try:
            send_report(session, job)
        except SendNotAllowed as err:
            log.warning("Auto-send for job %s skipped: %s", job_id, err.code)
