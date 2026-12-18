"""Users, their passwords and their login tokens."""

import uuid
from datetime import timedelta

from sqlalchemy import update
from sqlmodel import Session, select

from app.config import settings
from app.crud.customers import create_customer, get_customer_by_name
from app.crypto import burn_password_check, hash_password, hash_secret, new_token, verify_password
from app.models import AuthToken, Customer, User, as_utc, utcnow


class SignupConflict(Exception):
    def __init__(self, message: str):
        self.message = message


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.exec(select(User).where(User.email == normalize_email(email))).first()


def create_user(session: Session, email: str, password: str, customer_name: str) -> tuple[User, Customer]:
    """Sign up: a new customer (the account that owns jobs and the Gmail connection) and its first user."""
    email = normalize_email(email)
    if get_user_by_email(session, email):
        raise SignupConflict("An account with this email already exists")
    if get_customer_by_name(session, customer_name):
        raise SignupConflict("That customer name is taken")
    customer, _unused_api_key = create_customer(session, customer_name)
    return add_user(session, customer, email, password), customer


def add_user(session: Session, customer: Customer, email: str, password: str) -> User:
    """Another user for an existing customer (used by the seed script for customers made before users existed)."""
    user = User(customer_id=customer.id, email=normalize_email(email), password_hash=hash_password(password))
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def authenticate(session: Session, email: str, password: str) -> User | None:
    user = get_user_by_email(session, email)
    if user is None:
        burn_password_check(password)
        return None
    return user if verify_password(password, user.password_hash) else None


def issue_token(session: Session, user: User) -> tuple[str, AuthToken]:
    """A new bearer token for the user. Only its hash is stored, so it is returned here once."""
    token = new_token()
    now = utcnow()
    record = AuthToken(
        user_id=user.id,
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


def revoke_all_tokens(session: Session, user_id: uuid.UUID) -> int:
    now = utcnow()
    result = session.execute(
        update(AuthToken).where(AuthToken.user_id == user_id, AuthToken.revoked_at.is_(None)).values(revoked_at=now)
    )
    session.commit()
    return result.rowcount
