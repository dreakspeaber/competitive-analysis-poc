import uuid

from sqlmodel import Session, select

from app.models import EmailAccount, EmailAccountStatus


def get_active_email_account(session: Session, customer_id: uuid.UUID) -> EmailAccount | None:
    return session.exec(
        select(EmailAccount).where(
            EmailAccount.customer_id == customer_id,
            EmailAccount.status == EmailAccountStatus.active,
        )
    ).first()
