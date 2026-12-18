from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from app.crud.customers import get_customer_by_api_key
from app.db import SessionDep
from app.models import Customer

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Per-customer API key")


def current_customer(
    session: SessionDep,
    api_key: Annotated[str | None, Security(api_key_header)],
) -> Customer:
    """The customer is decided by the API key only, never by anything in the request body."""
    if not api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing X-API-Key header")
    customer = get_customer_by_api_key(session, api_key)
    if customer is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
    return customer


CurrentCustomer = Annotated[Customer, Depends(current_customer)]
