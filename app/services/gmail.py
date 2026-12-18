"""Sending one message through the Gmail API as the customer's own connected account."""

import base64
import time
from email.message import EmailMessage

import httpx

from app.config import settings
from app.services import http
from app.services.google_oauth import GoogleOAuthError

SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
RETRYABLE = {429, 500, 502, 503, 504}
MAX_TRIES = 3


class GmailSendError(GoogleOAuthError):
    pass


def _header(value: str) -> str:
    # Header injection guard: no line breaks in any header value.
    return " ".join(value.split())


def build_message(sender: str, recipient: str, subject: str, text: str, html: str) -> str:
    """A multipart/alternative message, base64url-encoded as Gmail's `raw` field wants it."""
    msg = EmailMessage()
    msg["From"] = _header(sender)
    msg["To"] = _header(recipient)
    msg["Subject"] = _header(subject)
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def send(access_token: str, raw: str) -> str:
    """Send and return Gmail's message id. Retries 429 and 5xx with backoff."""
    last = ""
    for attempt in range(MAX_TRIES):
        try:
            with http.client(timeout=30) as c:
                resp = c.post(SEND_URL, json={"raw": raw}, headers={"Authorization": f"Bearer {access_token}"})
        except httpx.HTTPError as err:
            last = f"network error: {type(err).__name__}"
        else:
            if resp.status_code == 200:
                return resp.json()["id"]
            reason = _reason(resp)
            if resp.status_code == 401:
                raise GmailSendError("gmail_auth_revoked", "Gmail rejected the access token")
            if resp.status_code == 403:
                raise GmailSendError("gmail_forbidden", f"Gmail refused to send: {reason}")
            if resp.status_code == 400:
                raise GmailSendError("gmail_bad_request", f"Gmail rejected the message: {reason}")
            if resp.status_code not in RETRYABLE:
                raise GmailSendError("gmail_error", f"Gmail answered {resp.status_code}: {reason}")
            last = f"Gmail answered {resp.status_code}: {reason}"
        if attempt < MAX_TRIES - 1:
            time.sleep(settings.gmail_retry_base_seconds * 2**attempt)
    raise GmailSendError("gmail_unavailable", f"Gave up after {MAX_TRIES} tries ({last})")


def _reason(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error", {})
        return str(err.get("message") or err.get("status") or "")[:300]
    except (ValueError, AttributeError):
        return ""
