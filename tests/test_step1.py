from fastapi.testclient import TestClient
from sqlmodel import Session

from app.crud.customers import create_customer
from app.db import engine
from app.main import app


def test_health():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}


def test_me_requires_a_valid_key():
    with TestClient(app) as client:
        assert client.get("/me").status_code == 401
        assert client.get("/me", headers={"X-API-Key": "not-a-key"}).status_code == 401


def test_me_identifies_the_customer_from_the_key():
    with TestClient(app) as client:
        with Session(engine) as session:
            a, key_a = create_customer(session, "Test A")
            a_id = str(a.id)
            _, key_b = create_customer(session, "Test B")
        ra = client.get("/me", headers={"X-API-Key": key_a}).json()
        rb = client.get("/me", headers={"X-API-Key": key_b}).json()
        assert ra == {"id": a_id, "name": "Test A", "sender_email": None}
        assert rb["name"] == "Test B"


def test_encrypt_round_trip():
    from app.crypto import decrypt, encrypt

    assert decrypt(encrypt("refresh-token")) == "refresh-token"
