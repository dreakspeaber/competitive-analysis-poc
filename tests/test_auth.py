from datetime import timedelta

from sqlmodel import Session, select

from app.crypto import hash_password, verify_password
from app.db import engine
from app.models import AuthToken, User, utcnow
from app.services.watchdog import run_once

PASSWORD = "correct-horse-battery"


def signup(client, email="u@auth.example", customer_name="Auth Co", password=PASSWORD):
    return client.post("/auth/signup", json={"email": email, "password": password, "customer_name": customer_name})


def login(client, email="u@auth.example", password=PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_password_hash_is_salted_and_verifies():
    a, b = hash_password("pw-12345678"), hash_password("pw-12345678")
    assert a != b and a.startswith("scrypt$")
    assert verify_password("pw-12345678", a) and not verify_password("wrong", a)
    assert not verify_password("pw-12345678", "garbage")


def test_signup_creates_user_and_customer_without_storing_the_password(client):
    r = signup(client, email="New@Auth.Example", customer_name="Signup Co")
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "new@auth.example" and body["customer_name"] == "Signup Co"
    assert "password" not in r.text
    with Session(engine) as s:
        user = s.exec(select(User).where(User.email == "new@auth.example")).one()
        assert PASSWORD not in user.password_hash


def test_signup_rejects_duplicates_and_weak_input(client):
    assert signup(client, email="dup@auth.example", customer_name="Dup Co").status_code == 201
    assert signup(client, email="DUP@auth.example", customer_name="Other Co").status_code == 409
    assert signup(client, email="other@auth.example", customer_name="Dup Co").status_code == 409
    assert signup(client, email="short@auth.example", customer_name="Short Co", password="short").status_code == 422
    assert signup(client, email="not-an-email", customer_name="Bad Co").status_code == 422


def test_login_returns_a_bearer_token_with_expiry(client):
    signup(client, email="login@auth.example", customer_name="Login Co")
    r = login(client, email="LOGIN@auth.example")
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["access_token"]
    assert body["expires_in_seconds"] == 24 * 60 * 60
    with Session(engine) as s:
        record = s.exec(select(AuthToken)).all()
        assert all(t.token_hash != body["access_token"] for t in record)  # only the hash is stored
    me = client.get("/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200 and me.json()["name"] == "Login Co"


def test_login_rejects_wrong_password_and_unknown_email(client):
    signup(client, email="wrong@auth.example", customer_name="Wrong Co")
    assert login(client, email="wrong@auth.example", password="not-the-password").status_code == 401
    assert login(client, email="nobody@auth.example").status_code == 401


def test_logout_ends_only_that_token(client):
    signup(client, email="out@auth.example", customer_name="Logout Co")
    t1, t2 = login(client, email="out@auth.example").json()["access_token"], login(client, email="out@auth.example").json()["access_token"]
    assert client.post("/auth/logout", headers=bearer(t1)).status_code == 204
    assert client.get("/me", headers=bearer(t1)).status_code == 401
    assert client.post("/auth/logout", headers=bearer(t1)).status_code == 401
    assert client.get("/me", headers=bearer(t2)).status_code == 200


def test_logout_all_ends_every_token_of_the_user(client):
    signup(client, email="all@auth.example", customer_name="All Co")
    t1, t2 = login(client, email="all@auth.example").json()["access_token"], login(client, email="all@auth.example").json()["access_token"]
    assert client.post("/auth/logout?all=true", headers=bearer(t1)).status_code == 204
    assert client.get("/me", headers=bearer(t2)).status_code == 401


def test_expired_token_is_rejected_and_cleaned_up(client):
    signup(client, email="exp@auth.example", customer_name="Expiry Co")
    token = login(client, email="exp@auth.example").json()["access_token"]
    with Session(engine) as s:
        user = s.exec(select(User).where(User.email == "exp@auth.example")).one()
        record = s.exec(select(AuthToken).where(AuthToken.user_id == user.id)).one()
        record.expires_at = utcnow() - timedelta(seconds=1)
        s.add(record)
        s.commit()
        user_id = user.id
    r = client.get("/me", headers=bearer(token))
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
    with Session(engine) as s:
        run_once(s, now=utcnow() + timedelta(days=2))
        assert s.exec(select(AuthToken).where(AuthToken.user_id == user_id)).all() == []


def test_every_customer_route_needs_a_token(client):
    for method, path in [
        ("get", "/me"), ("get", "/me/email-account"), ("delete", "/me/email-account"), ("post", "/oauth/google/start"),
        ("get", "/jobs"), ("post", "/jobs"), ("get", "/jobs/00000000-0000-0000-0000-000000000000"),
        ("post", "/auth/logout"),
    ]:
        assert getattr(client, method)(path).status_code == 401, (method, path)
