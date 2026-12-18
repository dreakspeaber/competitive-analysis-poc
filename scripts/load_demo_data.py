"""Load demo/<slug>/jobs.json and its results into the database, and set the customer's demo password.

Run from the project root:  python -m scripts.load_demo_data
  --customer "Customer A"      which export under demo/ to load (default Customer A)
  --password <pw>              the password to set (default: the DEMO_CUSTOMER_PASSWORD environment variable)

The customer is created if missing; if it exists, only its password is reset. Jobs and emails that are
already in the database are skipped. Emails are loaded without a Gmail account: connect your own in the UI.
"""

import argparse
import json
import os
import uuid
from datetime import datetime
from pathlib import Path

from sqlmodel import Session

from app.crud.customers import create_customer, get_customer_by_name
from app.crypto import hash_password
from app.db import create_db_and_tables, engine
from app.models import Email, Job
from scripts.export_demo_data import ROOT, slug


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--customer", default="Customer A")
    parser.add_argument("--password", default=os.environ.get("DEMO_CUSTOMER_PASSWORD"))
    args = parser.parse_args()
    if not args.password or len(args.password) < 8:
        parser.error("give a password of 8+ characters with --password or DEMO_CUSTOMER_PASSWORD")

    src = ROOT / slug(args.customer)
    export = json.loads((src / "jobs.json").read_text())
    create_db_and_tables()
    with Session(engine) as session:
        customer = get_customer_by_name(session, args.customer)
        if customer is None:
            customer = create_customer(session, args.customer, args.password)
        else:
            customer.password_hash = hash_password(args.password)
            session.add(customer)
            session.commit()

        added_jobs = added_emails = 0
        for row in export["jobs"]:
            job_id = uuid.UUID(row["id"])
            if session.get(Job, job_id):
                continue
            result_file = src / "results" / f"{row['id']}.json"
            session.add(Job(
                id=job_id, customer_id=customer.id, status=row["status"], request=row["request"],
                recipient_email=row["recipient_email"], send_on_complete=row["send_on_complete"],
                result=json.loads(result_file.read_text()) if result_file.exists() else None,
                model=row["model"], n8n_execution_id=row["n8n_execution_id"],
                error_code=row["error_code"], error_message=row["error_message"],
                created_at=_dt(row["created_at"]), started_at=_dt(row["started_at"]), finished_at=_dt(row["finished_at"]),
            ))
            added_jobs += 1
        session.commit()
        for row in export["emails"]:
            email_id = uuid.UUID(row["id"])
            if session.get(Email, email_id):
                continue
            session.add(Email(
                id=email_id, job_id=uuid.UUID(row["job_id"]), customer_id=customer.id, email_account_id=None,
                sender_email=row["sender_email"], recipient_email=row["recipient_email"], status=row["status"],
                gmail_message_id=row["gmail_message_id"], error_code=row["error_code"], error_message=row["error_message"],
                created_at=_dt(row["created_at"]), sent_at=_dt(row["sent_at"]),
            ))
            added_emails += 1
        session.commit()
    print(f"{args.customer}: password set; {added_jobs} jobs and {added_emails} emails loaded from {src}")


if __name__ == "__main__":
    main()
