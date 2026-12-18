"""Step 2: connecting a customer's own Gmail account."""

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from sqlmodel import Session, select

from app.db import engine
from app.models import EmailAccount, EmailAccountStatus, OAuthState, utcnow
from tests.fakes import GMAIL_SEND, make_customer


def connect(client, world, headers, code="good-code"):
    url = client.post("/oauth/google/start", headers=headers).json()["authorization_url"]
    state = world.authorize(url, code)
    return client.get("/oauth/google/callback", params={"state": state, "code": code})


def test_start_needs_a_bearer_token(client):
    assert client.post("/oauth/google/start").status_code == 401


def test_start_builds_a_pkce_offline_consent_url(client):
    _, h = make_customer()
    body = client.post("/oauth/google/start", headers=h).json()
    url = urlparse(body["authorization_url"])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "accounts.google.com"
    assert q["client_id"] == "test-client.apps.googleusercontent.com"
    assert q["redirect_uri"] == "http://testserver/oauth/google/callback"
    assert q["scope"].split() == ["openid", "email", GMAIL_SEND]
    assert q["code_challenge_method"] == "S256" and len(q["code_challenge"]) == 43
    assert q["access_type"] == "offline" and q["prompt"] == "consent" and q["response_type"] == "code"
    assert len(q["state"]) >= 40
    assert body["expires_in_seconds"] == 600


def test_full_connect_flow_stores_an_encrypted_refresh_token(client, world):
    cid, h = make_customer()
    resp = connect(client, world, h)
    assert resp.status_code == 200 and "Gmail connected" in resp.text and "owner-a@gmail.example" in resp.text
    assert resp.headers["cache-control"] == "no-store"
    assert client.get("/me", headers=h).json()["sender_email"] == "owner-a@gmail.example"
    acct = client.get("/me/email-account", headers=h).json()
    assert acct["status"] == "active" and acct["provider"] == "gmail"
    assert "refresh" not in str(acct).lower()
    with Session(engine) as s:
        row = s.exec(select(EmailAccount).where(EmailAccount.customer_id == cid)).one()
        assert b"refresh-owner-a" not in row.refresh_token_enc  # encrypted at rest
        assert GMAIL_SEND in row.scopes


def test_state_cannot_be_replayed(client, world):
    _, h = make_customer()
    url = client.post("/oauth/google/start", headers=h).json()["authorization_url"]
    state = world.authorize(url)
    assert client.get("/oauth/google/callback", params={"state": state, "code": "good-code"}).status_code == 200
    world.authorize(url)  # an attacker replays the same redirect
    again = client.get("/oauth/google/callback", params={"state": state, "code": "good-code"})
    assert again.status_code == 400 and "expired or already used" in again.text


def test_unknown_or_expired_state_is_refused(client, world):
    cid, h = make_customer()
    assert client.get("/oauth/google/callback", params={"state": "made-up", "code": "x"}).status_code == 400
    url = client.post("/oauth/google/start", headers=h).json()["authorization_url"]
    state = world.authorize(url)
    with Session(engine) as s:
        row = s.get(OAuthState, state)
        row.expires_at = utcnow() - timedelta(seconds=1)
        s.add(row)
        s.commit()
    assert client.get("/oauth/google/callback", params={"state": state, "code": "good-code"}).status_code == 400
    assert client.get("/me", headers=h).json()["sender_email"] is None


def test_user_cancels_on_the_consent_screen(client, world):
    _, h = make_customer()
    url = client.post("/oauth/google/start", headers=h).json()["authorization_url"]
    state = world.authorize(url)
    resp = client.get("/oauth/google/callback", params={"state": state, "error": "access_denied"})
    assert resp.status_code == 400 and "cancelled" in resp.text
    assert client.get("/me", headers=h).json()["sender_email"] is None


def test_unticked_gmail_permission_is_refused(client, world):
    _, h = make_customer()
    world.granted_scopes = "openid email"
    resp = connect(client, world, h)
    assert resp.status_code == 400 and "Permission to send email was not granted" in resp.text
    assert client.get("/me/email-account", headers=h).status_code == 404


def test_missing_refresh_token_is_refused(client, world):
    _, h = make_customer()
    world.return_refresh_token = False
    resp = connect(client, world, h)
    assert resp.status_code == 400 and "refresh token" in resp.text


def test_wrong_pkce_verifier_fails(client, world):
    _, h = make_customer()
    url = client.post("/oauth/google/start", headers=h).json()["authorization_url"]
    state = world.authorize(url)
    world.challenges["good-code"] = "not-the-challenge"
    assert client.get("/oauth/google/callback", params={"state": state, "code": "good-code"}).status_code == 400


def test_reconnect_replaces_the_account(client, world):
    cid, h = make_customer()
    connect(client, world, h)
    world.google_email = "Other@Gmail.example"
    connect(client, world, h)
    assert client.get("/me", headers=h).json()["sender_email"] == "other@gmail.example"
    with Session(engine) as s:
        assert len(s.exec(select(EmailAccount).where(EmailAccount.customer_id == cid)).all()) == 1


def test_each_customer_connects_their_own_account(client, world):
    _, ha = make_customer()
    _, hb = make_customer()
    connect(client, world, ha)
    world.google_email = "owner-b@gmail.example"
    connect(client, world, hb)
    assert client.get("/me", headers=ha).json()["sender_email"] == "owner-a@gmail.example"
    assert client.get("/me", headers=hb).json()["sender_email"] == "owner-b@gmail.example"


def test_disconnect_revokes_at_google(client, world):
    cid, h = make_customer()
    connect(client, world, h)
    assert client.delete("/me/email-account", headers=h).status_code == 204
    assert world.revoked == ["1//refresh-owner-a@gmail.example"]
    assert client.get("/me", headers=h).json()["sender_email"] is None
    assert client.get("/me/email-account", headers=h).json()["status"] == "revoked"
    with Session(engine) as s:
        row = s.exec(select(EmailAccount).where(EmailAccount.customer_id == cid)).one()
        assert row.status == EmailAccountStatus.revoked and row.refresh_token_enc == b""
    assert client.delete("/me/email-account", headers=h).status_code == 404
    # and connecting again brings it back
    connect(client, world, h)
    assert client.get("/me/email-account", headers=h).json()["status"] == "active"
