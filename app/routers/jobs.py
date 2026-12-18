import uuid

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlmodel import Session, select

from app.crud.email_accounts import get_active_email_account
from app.db import SessionDep
from app.models import Email, Job, JobStatus
from app.schemas import EmailOut, JobCreate, JobOut, SendIn
from app.security import CurrentCustomer
from app.services import jobs as job_service
from app.services import mailer, reports

router = APIRouter(prefix="/jobs", tags=["jobs"])


def job_out(session: Session, job: Job) -> JobOut:
    emails = session.exec(select(Email).where(Email.job_id == job.id).order_by(Email.created_at)).all()
    return JobOut(
        **job.model_dump(include=set(JobOut.model_fields) - {"has_result", "emails"}),
        has_result=job.result is not None,
        emails=[EmailOut(**e.model_dump()) for e in emails],
    )


def _own_job(session: Session, customer_id: uuid.UUID, job_id: uuid.UUID) -> Job:
    job = job_service.get_job(session, customer_id, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


@router.post("", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
def create_job(data: JobCreate, customer: CurrentCustomer, session: SessionDep) -> JobOut:
    """Starts one analysis. Returns at once; poll GET /jobs/{id}. A job that could not start comes back `failed`."""
    account = get_active_email_account(session, customer.id)
    recipient = str(data.recipient_email) if data.recipient_email else None
    if data.send_on_complete and account is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "send_on_complete needs a connected Gmail account: POST /oauth/google/start")
    if recipient and account and mailer.same_address(recipient, account.sender_email):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, mailer.RECIPIENT_IS_SENDER)
    job = job_service.create_job(session, customer, data, recipient)
    return job_out(session, job)


@router.get("", response_model=list[JobOut])
def list_jobs(customer: CurrentCustomer, session: SessionDep, limit: int = Query(50, ge=1, le=200)) -> list[JobOut]:
    return [job_out(session, j) for j in job_service.list_jobs(session, customer.id, limit)]


@router.get("/{job_id}", response_model=JobOut)
def read_job(job_id: uuid.UUID, customer: CurrentCustomer, session: SessionDep) -> JobOut:
    return job_out(session, _own_job(session, customer.id, job_id))


def _completed(session: Session, customer_id: uuid.UUID, job_id: uuid.UUID) -> Job:
    job = _own_job(session, customer_id, job_id)
    if job.status != JobStatus.completed or not job.result:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The job is {job.status.value}; the report exists once it is completed")
    return job


@router.get("/{job_id}/result")
def read_result(job_id: uuid.UUID, customer: CurrentCustomer, session: SessionDep) -> dict:
    return _completed(session, customer.id, job_id).result


@router.get("/{job_id}/report", response_class=HTMLResponse)
def read_report(
    job_id: uuid.UUID, customer: CurrentCustomer, session: SessionDep, format: str = Query("html", pattern="^(html|text)$")
):
    """The report exactly as it is emailed: `format=html` (default) or `format=text`."""
    job = _completed(session, customer.id, job_id)
    if format == "text":
        return PlainTextResponse(reports.render_text(job))
    return HTMLResponse(reports.render_html(job), headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


@router.post("/{job_id}/send", response_model=EmailOut, status_code=status.HTTP_201_CREATED)
def send_report(job_id: uuid.UUID, customer: CurrentCustomer, session: SessionDep, data: SendIn | None = None) -> EmailOut:
    """Emails the report from the connected Gmail account. The result's `status` says whether Gmail accepted it."""
    job = _own_job(session, customer.id, job_id)
    if get_active_email_account(session, customer.id) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Connect a Gmail account first: POST /oauth/google/start")
    recipient = str(data.recipient_email) if data and data.recipient_email else None
    try:
        email = mailer.send_report(session, job, recipient)
    except mailer.SendNotAllowed as err:
        raise HTTPException(err.status_code, err.message) from None
    return EmailOut(**email.model_dump())
