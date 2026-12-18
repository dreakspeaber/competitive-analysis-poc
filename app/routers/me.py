from fastapi import APIRouter

from app.crud.email_accounts import get_active_email_account
from app.db import SessionDep
from app.schemas import MeOut
from app.security import CurrentAuth

router = APIRouter(tags=["me"])


@router.get("/me", response_model=MeOut)
def read_me(auth: CurrentAuth, session: SessionDep) -> MeOut:
    customer = auth.customer
    account = get_active_email_account(session, customer.id)
    return MeOut(
        id=customer.id, name=customer.name, sender_email=account.sender_email if account else None, user_email=auth.user.email
    )
