"""Step 5: the watchdog fails jobs n8n never finished and emails a crash left pending."""

import uuid
from datetime import timedelta

from sqlmodel import Session

from app.db import engine
from app.models import Email, EmailStatus, Job, utcnow
from app.services import watchdog
from tests.fakes import job_request, make_customer


def test_stale_jobs_time_out_and_late_callbacks_are_refused(client, world):
    cid, h = make_customer()
    stale = client.post("/jobs", json=job_request(), headers=h).json()
    p_stale = world.last_trigger()
    world.callback(client, p_stale, {"event": "running"})
    fresh = client.post("/jobs", json=job_request(), headers=h).json()

    with Session(engine) as s:
        job = s.get(Job, uuid.UUID(stale["id"]))
        job.started_at = utcnow() - timedelta(minutes=11)
        s.add(job)
        email = Email(job_id=job.id, customer_id=cid, recipient_email="x@y.example", created_at=utcnow() - timedelta(minutes=11))
        s.add(email)
        s.commit()
        email_id = email.id
        counts = watchdog.run_once(s)
    assert counts["jobs_timed_out"] == 1 and counts["emails_interrupted"] == 1

    got = client.get(f"/jobs/{stale['id']}", headers=h).json()
    assert got["status"] == "failed" and got["error_code"] == "timeout"
    assert client.get(f"/jobs/{fresh['id']}", headers=h).json()["status"] == "queued"
    with Session(engine) as s:
        assert s.get(Email, email_id).status == EmailStatus.failed
    # n8n finishing after the watchdog gave up changes nothing
    assert world.callback(client, p_stale, {"event": "failed"}).status_code == 409


def test_queued_job_that_never_started_times_out(client, world):
    _, h = make_customer()
    job = client.post("/jobs", json=job_request(), headers=h).json()
    with Session(engine) as s:
        watchdog.run_once(s, now=utcnow() + timedelta(minutes=11))
    assert client.get(f"/jobs/{job['id']}", headers=h).json()["error_code"] == "timeout"
