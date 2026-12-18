"""The one authentication check for customer routes: `Authorization: Bearer <token>` from POST /auth/login."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.crud.users import get_valid_token, touch_token
from app.db import SessionDep
from app.models import AuthToken, Customer, User

bearer_scheme = HTTPBearer(auto_error=False, description="The access_token from POST /auth/login")


@dataclass
class Auth:
    user: User
    customer: Customer
    token: AuthToken


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"})


def current_auth(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)],
) -> Auth:
    """The customer is decided by the token only, never by anything in the request body."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized("Missing bearer token: send Authorization: Bearer <token> from POST /auth/login")
    record = get_valid_token(session, credentials.credentials)
    if record is None:
        raise _unauthorized("Invalid, expired or logged-out token")
    user = session.get(User, record.user_id)
    customer = session.get(Customer, user.customer_id) if user else None
    if user is None or customer is None:
        raise _unauthorized("Invalid, expired or logged-out token")
    touch_token(session, record)
    return Auth(user=user, customer=customer, token=record)


CurrentAuth = Annotated[Auth, Depends(current_auth)]


def current_customer(auth: CurrentAuth) -> Customer:
    return auth.customer


CurrentCustomer = Annotated[Customer, Depends(current_customer)]
