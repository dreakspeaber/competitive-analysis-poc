"""Google OAuth 2.0 for the web-server flow, with PKCE, asking only for gmail.send plus the user's email.

Nothing here logs or returns a token to an API caller. Refresh tokens are encrypted by the caller before storage.
"""

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from app.config import settings
from app.services import http

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
SCOPES = ["openid", "email", GMAIL_SEND_SCOPE]
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


class GoogleOAuthError(Exception):
    """A failure the user can act on. `code` is stable and safe to show; `message` never holds a token."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class GoogleAuthRevoked(GoogleOAuthError):
    """The refresh token no longer works (revoked, expired or password changed). The user must reconnect."""


@dataclass
class TokenGrant:
    refresh_token: str
    access_token: str
    scopes: list[str]
    email: str


def pkce_pair() -> tuple[str, str]:
    """(code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorization_url(state: str, code_challenge: str) -> str:
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",  # we need a refresh token to send later, without the user present
        "prompt": "consent",  # Google only returns a refresh token on consent, so always ask
        "include_granted_scopes": "false",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _post_token(data: dict) -> dict:
    payload = {
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret.get_secret_value(),
        **data,
    }
    try:
        with http.client() as c:
            resp = c.post(TOKEN_URL, data=payload)
    except httpx.HTTPError as err:
        raise GoogleOAuthError("google_unreachable", f"Could not reach Google: {type(err).__name__}") from None
    body = _json(resp)
    if resp.status_code == 200:
        return body
    error = body.get("error", "")
    if error == "invalid_grant":
        raise GoogleAuthRevoked("gmail_auth_revoked", "Google refused the grant (revoked, expired or already used)")
    if error in ("invalid_client", "unauthorized_client"):
        raise GoogleOAuthError("google_client_misconfigured", f"Google rejected the OAuth client: {error}")
    raise GoogleOAuthError("google_token_error", f"Google token endpoint answered {resp.status_code} {error}".strip())


def _json(resp: httpx.Response) -> dict:
    try:
        body = resp.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _id_token_claims(id_token: str) -> dict:
    """Claims of an ID token received straight from Google's token endpoint over TLS.

    OpenID Connect Core 3.1.3.7 lets a client that got the token directly from the token endpoint
    rely on TLS instead of checking the signature; we still check issuer and audience.
    """
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        raise GoogleOAuthError("google_token_error", "Google returned an unreadable ID token") from None
    if claims.get("iss") not in ISSUERS or claims.get("aud") != settings.google_client_id:
        raise GoogleOAuthError("google_token_error", "The ID token was not issued for this app")
    return claims


def exchange_code(code: str, code_verifier: str) -> TokenGrant:
    body = _post_token({
        "grant_type": "authorization_code",
        "code": code,
        "code_verifier": code_verifier,
        "redirect_uri": settings.google_redirect_uri,
    })
    scopes = body.get("scope", "").split()
    if GMAIL_SEND_SCOPE not in scopes:
        # Google's consent screen lets people untick individual scopes.
        raise GoogleOAuthError("gmail_scope_missing", "Permission to send email was not granted. Connect again and tick it.")
    if not body.get("refresh_token"):
        raise GoogleOAuthError("no_refresh_token", "Google did not return a refresh token. Connect again.")
    claims = _id_token_claims(body.get("id_token", ""))
    email = claims.get("email")
    if not email or claims.get("email_verified") is not True:
        raise GoogleOAuthError("email_unverified", "The Google account has no verified email address")
    return TokenGrant(body["refresh_token"], body.get("access_token", ""), scopes, email.lower())


def refresh_access_token(refresh_token: str) -> str:
    body = _post_token({"grant_type": "refresh_token", "refresh_token": refresh_token})
    if not body.get("access_token"):
        raise GoogleOAuthError("google_token_error", "Google returned no access token")
    return body["access_token"]


def revoke(token: str) -> bool:
    """Best effort: True if Google confirmed, or the token was already invalid."""
    try:
        with http.client() as c:
            resp = c.post(REVOKE_URL, data={"token": token})
    except httpx.HTTPError:
        return False
    return resp.status_code == 200 or _json(resp).get("error") == "invalid_token"
