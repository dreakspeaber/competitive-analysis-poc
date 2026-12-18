"""Sign up, log in (returns a bearer token) and log out."""

from fastapi import APIRouter, HTTPException, Query, Response, status

from app.crud.users import SignupConflict, authenticate, create_user, issue_token, revoke_all_tokens, revoke_token
from app.db import SessionDep
from app.models import as_utc
from app.schemas import LoginIn, SignupIn, TokenOut, UserOut
from app.security import CurrentAuth

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(data: SignupIn, session: SessionDep) -> UserOut:
    """Creates a customer and its first user. Then log in with POST /auth/login."""
    try:
        user, customer = create_user(session, str(data.email), data.password, data.customer_name)
    except SignupConflict as err:
        raise HTTPException(status.HTTP_409_CONFLICT, err.message) from None
    return UserOut(id=user.id, email=user.email, customer_id=customer.id, customer_name=customer.name, created_at=user.created_at)


@router.post("/login", response_model=TokenOut)
def login(data: LoginIn, session: SessionDep) -> TokenOut:
    """Returns a bearer token. Send it as `Authorization: Bearer <access_token>` on every other call."""
    user = authenticate(session, str(data.email), data.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    token, record = issue_token(session, user)
    expires_at = as_utc(record.expires_at)
    return TokenOut(
        access_token=token,
        expires_at=expires_at,
        expires_in_seconds=int((expires_at - as_utc(record.created_at)).total_seconds()),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(auth: CurrentAuth, session: SessionDep, all_sessions: bool = Query(False, alias="all")) -> Response:
    """Ends this token at once. `?all=true` ends every token of this user."""
    if all_sessions:
        revoke_all_tokens(session, auth.user.id)
    else:
        revoke_token(session, auth.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
