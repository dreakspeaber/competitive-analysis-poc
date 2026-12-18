from datetime import timedelta

from sqlmodel import Session, select

from app.crypto import hash_password, verify_password
from app.db import engine
from app.models import AuthToken, Customer, utcnow
from app.services.watchdog import run_once

PASSWORD = "correct-horse-battery"


def signup(client, name, password=PASSWORD):
    return client.post("/auth/signup", json={"name": name, "password": password})


def login(client, name, password=PASSWORD):
    return client.post("/auth/login", json={"name": name, "password": password})


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_password_hash_is_salted_and_verifies():
    a, b = hash_password("pw-12345678"), hash_password("pw-12345678")
    assert a != b and a.startswith("scrypt$")
    assert verify_password("pw-12345678", a) and not verify_password("wrong", a)
    assert not verify_password("pw-12345678", "garbage")


def test_signup_creates_a_customer_without_storing_the_password(client):
    r = signup(client, "Signup Co")
    assert r.status_code == 201
    assert set(r.json()) == {"id", "name", "created_at"} and r.json()["name"] == "Signup Co"
    with Session(engine) as s:
        customer = s.exec(select(Customer).where(Customer.name == "Signup Co")).one()
        assert PASSWORD not in customer.password_hash


def test_signup_needs_no_email_and_rejects_duplicates_and_weak_input(client):
    assert signup(client, "Dup Co").status_code == 201
    assert signup(client, "Dup Co").status_code == 409
    assert signup(client, "Short Co", password="short").status_code == 422
    assert client.post("/auth/signup", json={"name": "Mail Co", "password": PASSWORD, "email": "a@b.example"}).status_code == 422


def test_login_returns_a_bearer_token_with_expiry(client):
    signup(client, "Login Co")
    r = login(client, "Login Co")
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["access_token"]
    assert body["expires_in_seconds"] == 24 * 60 * 60
    with Session(engine) as s:
        assert all(t.token_hash != body["access_token"] for t in s.exec(select(AuthToken)).all())  # only the hash is stored
    me = client.get("/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200 and me.json()["name"] == "Login Co"


def test_login_rejects_wrong_password_and_unknown_name(client):
    signup(client, "Wrong Co")
    assert login(client, "Wrong Co", password="not-the-password").status_code == 401
    assert login(client, "Nobody Co").status_code == 401


def test_logout_ends_only_that_token(client):
    signup(client, "Logout Co")
    t1, t2 = login(client, "Logout Co").json()["access_token"], login(client, "Logout Co").json()["access_token"]
    assert client.post("/auth/logout", headers=bearer(t1)).status_code == 204
    assert client.get("/me", headers=bearer(t1)).status_code == 401
    assert client.post("/auth/logout", headers=bearer(t1)).status_code == 401
    assert client.get("/me", headers=bearer(t2)).status_code == 200


def test_logout_all_ends_every_token_of_the_customer(client):
    signup(client, "All Co")
    t1, t2 = login(client, "All Co").json()["access_token"], login(client, "All Co").json()["access_token"]
    assert client.post("/auth/logout?all=true", headers=bearer(t1)).status_code == 204
    assert client.get("/me", headers=bearer(t2)).status_code == 401


def test_expired_token_is_rejected_and_cleaned_up(client):
    signup(client, "Expiry Co")
    token = login(client, "Expiry Co").json()["access_token"]
    with Session(engine) as s:
        customer = s.exec(select(Customer).where(Customer.name == "Expiry Co")).one()
        record = s.exec(select(AuthToken).where(AuthToken.customer_id == customer.id)).one()
        record.expires_at = utcnow() - timedelta(seconds=1)
        s.add(record)
        s.commit()
        customer_id = customer.id
    r = client.get("/me", headers=bearer(token))
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    with Session(engine) as s:
        run_once(s, now=utcnow() + timedelta(days=2))
        assert s.exec(select(AuthToken).where(AuthToken.customer_id == customer_id)).all() == []


def test_every_customer_route_needs_a_token(client):
    for method, path in [
        ("get", "/me"), ("get", "/me/email-account"), ("delete", "/me/email-account"), ("post", "/oauth/google/start"),
        ("get", "/jobs"), ("post", "/jobs"), ("get", "/jobs/00000000-0000-0000-0000-000000000000"),
        ("post", "/auth/logout"),
    ]:
        assert getattr(client, method)(path).status_code == 401, (method, path)
