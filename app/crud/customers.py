"""Customers, their passwords and their login tokens."""

import uuid
from datetime import timedelta

from sqlalchemy import update
from sqlmodel import Session, select

from app.config import settings
from app.crypto import burn_password_check, hash_password, hash_secret, new_token, verify_password
from app.models import AuthToken, Customer, as_utc, utcnow


class SignupConflict(Exception):
    def __init__(self, message: str):
        self.message = message


def get_customer_by_name(session: Session, name: str) -> Customer | None:
    return session.exec(select(Customer).where(Customer.name == name)).first()


def create_customer(session: Session, name: str, password: str) -> Customer:
    """Sign up. Only a hash of the password is stored."""
    if get_customer_by_name(session, name):
        raise SignupConflict("That customer name is taken")
    customer = Customer(name=name, password_hash=hash_password(password))
    session.add(customer)
    session.commit()
    session.refresh(customer)
    return customer


def authenticate(session: Session, name: str, password: str) -> Customer | None:
    customer = get_customer_by_name(session, name)
    if customer is None:
        burn_password_check(password)
        return None
    return customer if verify_password(password, customer.password_hash) else None


def issue_token(session: Session, customer: Customer) -> tuple[str, AuthToken]:
    """A new bearer token. Only its hash is stored, so it is returned here once."""
    token = new_token()
    now = utcnow()
    record = AuthToken(
        customer_id=customer.id,
        token_hash=hash_secret(token),
        created_at=now,
        expires_at=now + timedelta(minutes=settings.auth_token_ttl_minutes),
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return token, record


def get_valid_token(session: Session, token: str) -> AuthToken | None:
    """The token's record if it exists, is not logged out and has not expired."""
    record = session.exec(select(AuthToken).where(AuthToken.token_hash == hash_secret(token))).first()
    if record is None or record.revoked_at is not None or as_utc(record.expires_at) <= utcnow():
        return None
    return record


def touch_token(session: Session, record: AuthToken) -> None:
    record.last_used_at = utcnow()
    session.add(record)
    session.commit()


def revoke_token(session: Session, record: AuthToken) -> None:
    record.revoked_at = utcnow()
    session.add(record)
    session.commit()


def revoke_all_tokens(session: Session, customer_id: uuid.UUID) -> int:
    result = session.execute(
        update(AuthToken)
        .where(AuthToken.customer_id == customer_id, AuthToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    session.commit()
    return result.rowcount
