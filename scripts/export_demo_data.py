"""Export one customer's jobs, results, rendered reports and email log to demo/<slug>/ so they can be committed.

Run from the project root:  python -m scripts.export_demo_data ["Customer A"]
Nothing secret is written: no password hash, bearer tokens, callback token hashes or Gmail refresh tokens.
Load the export into another database with  python -m scripts.load_demo_data
"""

import json
import re
import sys
from pathlib import Path

from sqlmodel import Session, select

from app.crud.customers import get_customer_by_name
from app.db import create_db_and_tables, engine
from app.models import Email, Job, JobStatus
from app.services import reports

ROOT = Path(__file__).resolve().parent.parent / "demo"
JOB_FIELDS = [
    "id", "status", "request", "recipient_email", "send_on_complete", "model", "n8n_execution_id",
    "error_code", "error_message", "created_at", "started_at", "finished_at",
]
EMAIL_FIELDS = [
    "id", "job_id", "sender_email", "recipient_email", "status", "gmail_message_id",
    "error_code", "error_message", "created_at", "sent_at",
]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def main(name: str) -> None:
    create_db_and_tables()
    out = ROOT / slug(name)
    with Session(engine) as session:
        customer = get_customer_by_name(session, name)
        if customer is None:
            sys.exit(f"{name}: no such customer")
        jobs = session.exec(select(Job).where(Job.customer_id == customer.id).order_by(Job.created_at)).all()
        emails = session.exec(select(Email).where(Email.customer_id == customer.id).order_by(Email.created_at)).all()

        for sub in ("results", "reports"):
            (out / sub).mkdir(parents=True, exist_ok=True)
        index = []
        for job in jobs:
            row = json.loads(job.model_dump_json(include=set(JOB_FIELDS)))
            row["has_result"] = job.result is not None
            if job.result is not None:
                (out / "results" / f"{job.id}.json").write_text(json.dumps(job.result, indent=2, ensure_ascii=False) + "\n")
            if job.status == JobStatus.completed and job.result:
                (out / "reports" / f"{job.id}.html").write_text(reports.render_html(job))
                (out / "reports" / f"{job.id}.txt").write_text(reports.render_text(job))
            index.append({k: row.get(k) for k in [*JOB_FIELDS, "has_result"]})

        export = {
            "customer": {"name": customer.name},
            "jobs": index,
            "emails": [json.loads(e.model_dump_json(include=set(EMAIL_FIELDS))) for e in emails],
        }
        (out / "jobs.json").write_text(json.dumps(export, indent=2, ensure_ascii=False) + "\n")
    print(f"{name}: {len(jobs)} jobs and {len(emails)} emails written to {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "Customer A")
