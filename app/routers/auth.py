"""Sign up, log in (returns a bearer token) and log out."""

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.crud.customers import SignupConflict, authenticate, create_customer, issue_token, revoke_all_tokens, revoke_token
from app.db import SessionDep
from app.models import as_utc
from app.schemas import CustomerOut, LoginIn, SignupIn, TokenOut
from app.security import CurrentAuth

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
def signup(data: SignupIn, session: SessionDep) -> CustomerOut:
    """Creates a customer. Then log in with POST /auth/login."""
    try:
        customer = create_customer(session, data.name, data.password)
    except SignupConflict as err:
        raise HTTPException(status.HTTP_409_CONFLICT, err.message) from None
    return CustomerOut(id=customer.id, name=customer.name, created_at=customer.created_at)


@router.post("/login", response_model=TokenOut)
def login(data: LoginIn, session: SessionDep) -> TokenOut:
    """Returns a bearer token. Send it as `Authorization: Bearer <access_token>` on every other call."""
    customer = authenticate(session, data.name, data.password)
    if customer is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong name or password")
    token, record = issue_token(session, customer)
    expires_at = as_utc(record.expires_at)
    return TokenOut(
        access_token=token,
        expires_at=expires_at,
        expires_in_seconds=int((expires_at - as_utc(record.created_at)).total_seconds()),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(auth: CurrentAuth, session: SessionDep, all_sessions: bool = Query(False, alias="all")) -> Response:
    """Ends this token at once. `?all=true` ends every token of this customer."""
    if all_sessions:
        revoke_all_tokens(session, auth.customer.id)
    else:
        revoke_token(session, auth.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
