"""Request and response models. Nothing here ever carries a token or secret."""

import uuid

from pydantic import BaseModel


class MeOut(BaseModel):
    id: uuid.UUID
    name: str
    sender_email: str | None
