"""Connecting each customer's own Gmail account (Google OAuth, web-server flow with PKCE)."""

import html
import logging

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response

from app.config import settings
from app.crud.email_accounts import (
    consume_oauth_state,
    create_oauth_state,
    get_email_account,
    mark_account,
    upsert_email_account,
)
from app.crypto import decrypt
from app.db import SessionDep
from app.models import EmailAccountStatus
from app.schemas import ConnectStartOut, EmailAccountOut
from app.security import CurrentCustomer
from app.services import google_oauth
from app.services.google_oauth import GoogleOAuthError

log = logging.getLogger(__name__)
router = APIRouter(tags=["gmail"])


@router.post("/oauth/google/start", response_model=ConnectStartOut)
def start_connect(customer: CurrentCustomer, session: SessionDep) -> ConnectStartOut:
    """Returns the Google consent URL. Open it in a browser signed in to the Gmail account that should send reports."""
    if not settings.google_client_id or not settings.google_client_secret.get_secret_value():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Google OAuth is not configured on the server")
    verifier, challenge = google_oauth.pkce_pair()
    state = create_oauth_state(session, customer.id, verifier)
    return ConnectStartOut(
        authorization_url=google_oauth.authorization_url(state, challenge),
        expires_in_seconds=settings.oauth_state_ttl_minutes * 60,
    )


def _page(title: str, message: str, ok: bool, code: int = 200) -> HTMLResponse:
    colour = "#047857" if ok else "#b91c1c"
    body = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{t}</title></head>"
        "<body style='font-family:Arial,sans-serif;max-width:560px;margin:64px auto;padding:0 16px;'>"
        "<h1 style='color:{c};font-size:22px;'>{t}</h1><p>{m}</p></body></html>"
    ).format(t=html.escape(title), m=html.escape(message), c=colour)
    # The page is reached with a one-time code in its URL: never cache it, never leak it in a Referer.
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    return HTMLResponse(body, status_code=code, headers=headers)


@router.get("/oauth/google/callback", response_class=HTMLResponse, include_in_schema=False)
def oauth_callback(request: Request, session: SessionDep) -> HTMLResponse:
    """Google redirects the browser here. No API key: the one-time `state` identifies the customer."""
    q = request.query_params
    state_value = q.get("state", "")
    oauth_state = consume_oauth_state(session, state_value) if state_value else None
    if oauth_state is None:
        return _page("Link expired", "This sign-in link is invalid, expired or already used. Start connecting again.", False, 400)
    if q.get("error"):
        reason = "You cancelled the Google sign-in." if q["error"] == "access_denied" else f"Google reported: {q['error']}."
        return _page("Gmail not connected", reason + " Start connecting again to retry.", False, 400)
    if not q.get("code"):
        return _page("Gmail not connected", "Google did not send an authorization code.", False, 400)

    try:
        grant = google_oauth.exchange_code(q["code"], oauth_state.code_verifier)
    except GoogleOAuthError as err:
        log.warning("Gmail connect failed for customer %s: %s", oauth_state.customer_id, err.code)
        return _page("Gmail not connected", err.message, False, 400)

    upsert_email_account(session, oauth_state.customer_id, grant.email, grant.refresh_token, grant.scopes)
    return _page("Gmail connected", f"Reports will be sent from {grant.email}. You can close this tab.", True)


def _account_out(account) -> EmailAccountOut:
    return EmailAccountOut(
        provider=account.provider,
        sender_email=account.sender_email,
        status=account.status,
        last_error=account.last_error,
        connected_at=account.created_at,
        updated_at=account.updated_at,
    )


@router.get("/me/email-account", response_model=EmailAccountOut)
def read_email_account(customer: CurrentCustomer, session: SessionDep) -> EmailAccountOut:
    account = get_email_account(session, customer.id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Gmail account connected")
    return _account_out(account)


@router.delete("/me/email-account", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_email_account(customer: CurrentCustomer, session: SessionDep) -> Response:
    """Revokes the grant at Google and stops sending. Connect again to resume."""
    account = get_email_account(session, customer.id)
    if account is None or account.status == EmailAccountStatus.revoked:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Gmail account connected")
    revoked = google_oauth.revoke(decrypt(account.refresh_token_enc))
    mark_account(session, account, EmailAccountStatus.revoked, None if revoked else "Disconnected here; Google did not confirm the revoke")
    account.refresh_token_enc = b""  # nothing left to leak
    session.add(account)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
