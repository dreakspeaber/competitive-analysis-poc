import uuid
from datetime import timedelta

from sqlalchemy import update
from sqlmodel import Session, select

from app.config import settings
from app.crypto import encrypt, new_token
from app.models import EmailAccount, EmailAccountStatus, OAuthState, utcnow


def get_active_email_account(session: Session, customer_id: uuid.UUID) -> EmailAccount | None:
    return session.exec(
        select(EmailAccount).where(
            EmailAccount.customer_id == customer_id,
            EmailAccount.status == EmailAccountStatus.active,
        )
    ).first()


def get_email_account(session: Session, customer_id: uuid.UUID) -> EmailAccount | None:
    return session.exec(select(EmailAccount).where(EmailAccount.customer_id == customer_id)).first()


def upsert_email_account(
    session: Session, customer_id: uuid.UUID, sender_email: str, refresh_token: str, scopes: list[str]
) -> EmailAccount:
    """One Gmail account per customer: connecting again replaces the old one."""
    account = get_email_account(session, customer_id) or EmailAccount(customer_id=customer_id, sender_email=sender_email, refresh_token_enc=b"")
    account.sender_email = sender_email
    account.refresh_token_enc = encrypt(refresh_token)
    account.scopes = " ".join(scopes)
    account.status = EmailAccountStatus.active
    account.last_error = None
    account.updated_at = utcnow()
    session.add(account)
    session.commit()
    session.refresh(account)
    return account


def mark_account(session: Session, account: EmailAccount, status: EmailAccountStatus, error: str | None) -> None:
    account.status = status
    account.last_error = error
    account.updated_at = utcnow()
    session.add(account)
    session.commit()


def create_oauth_state(session: Session, customer_id: uuid.UUID, code_verifier: str) -> str:
    state = new_token()
    session.add(OAuthState(
        state=state,
        customer_id=customer_id,
        code_verifier=code_verifier,
        expires_at=utcnow() + timedelta(minutes=settings.oauth_state_ttl_minutes),
    ))
    session.commit()
    return state


def consume_oauth_state(session: Session, state: str) -> OAuthState | None:
    """Mark the state used, once. Returns None if unknown, expired or already used (replay)."""
    now = utcnow()
    result = session.execute(
        update(OAuthState)
        .where(OAuthState.state == state, OAuthState.used_at.is_(None), OAuthState.expires_at > now)
        .values(used_at=now)
    )
    session.commit()
    if result.rowcount != 1:
        return None
    return session.get(OAuthState, state)
