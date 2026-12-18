from fastapi.testclient import TestClient

from app.main import app


def test_health():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}


def _signup_and_login(client, email: str, customer_name: str, password: str = "correct-horse-battery") -> dict:
    r = client.post("/auth/signup", json={"email": email, "password": password, "customer_name": customer_name})
    assert r.status_code == 201, r.text
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_me_requires_a_valid_token():
    with TestClient(app) as client:
        assert client.get("/me").status_code == 401
        assert client.get("/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
        assert client.get("/me", headers={"X-API-Key": "anything"}).status_code == 401


def test_me_identifies_the_customer_from_the_token():
    with TestClient(app) as client:
        ha = _signup_and_login(client, "a@step1.example", "Test A")
        hb = _signup_and_login(client, "b@step1.example", "Test B")
        ra = client.get("/me", headers=ha).json()
        rb = client.get("/me", headers=hb).json()
        assert ra["name"] == "Test A" and ra["user_email"] == "a@step1.example" and ra["sender_email"] is None
        assert rb["name"] == "Test B" and ra["id"] != rb["id"]


def test_encrypt_round_trip():
    from app.crypto import decrypt, encrypt

    assert decrypt(encrypt("refresh-token")) == "refresh-token"
