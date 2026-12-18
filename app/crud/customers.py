from sqlmodel import Session, select

from app.crypto import hash_secret, new_token
from app.models import Customer


def create_customer(session: Session, name: str) -> tuple[Customer, str]:
    """Create a customer and return it with its API key. Only the key's hash is stored."""
    api_key = new_token()
    customer = Customer(name=name, api_key_hash=hash_secret(api_key))
    session.add(customer)
    session.commit()
    session.refresh(customer)
    return customer, api_key


def get_customer_by_api_key(session: Session, api_key: str) -> Customer | None:
    return session.exec(select(Customer).where(Customer.api_key_hash == hash_secret(api_key))).first()


def get_customer_by_name(session: Session, name: str) -> Customer | None:
    return session.exec(select(Customer).where(Customer.name == name)).first()
