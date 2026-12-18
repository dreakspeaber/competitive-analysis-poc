"""Stand-ins for Google and n8n that follow their real request and response shapes."""

import base64
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from urllib.parse import parse_qs, urlparse

import httpx
from sqlmodel import Session

CLIENT_ID = "test-client.apps.googleusercontent.com"
GMAIL_SEND = "https://www.googleapis.com/auth/gmail.send"


def b64url(obj: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


def id_token(email: str, verified: bool = True, aud: str = CLIENT_ID) -> str:
    claims = {"iss": "https://accounts.google.com", "aud": aud, "sub": "1234", "email": email, "email_verified": verified}
    return f"{b64url({'alg': 'RS256'})}.{b64url(claims)}.signature"


@dataclass
class FakeWorld:
    # Google
    google_email: str = "owner-a@gmail.example"
    granted_scopes: str = f"openid email {GMAIL_SEND}"
    return_refresh_token: bool = True
    refresh_fails: bool = False  # invalid_grant on refresh (revoked)
    challenges: dict = field(default_factory=dict)  # code -> PKCE challenge
    revoked: list = field(default_factory=list)
    # Gmail
    gmail_statuses: list = field(default_factory=list)  # consumed one per call; empty means 200
    sent: list = field(default_factory=list)  # parsed email.message objects
    gmail_calls: int = 0
    # n8n
    n8n_status: int = 202
    n8n_down: bool = False
    triggers: list = field(default_factory=list)  # (headers, payload)

    def authorize(self, authorization_url: str, code: str = "good-code") -> str:
        """What Google does after the user consents: remembers the PKCE challenge and returns the state."""
        q = parse_qs(urlparse(authorization_url).query)
        self.challenges[code] = q["code_challenge"][0]
        return q["state"][0]

    def handle(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "oauth2.googleapis.com" and path == "/token":
            return self._token(dict(parse_qs(request.content.decode())))
        if host == "oauth2.googleapis.com" and path == "/revoke":
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200)
        if host == "gmail.googleapis.com":
            return self._gmail(request)
        if host == "n8n.test":
            return self._n8n(request)
        raise AssertionError(f"Unexpected outbound call: {request.method} {request.url}")

    def _token(self, form: dict) -> httpx.Response:
        f = {k: v[0] for k, v in form.items()}
        assert f["client_id"] == CLIENT_ID and f["client_secret"] == "test-client-secret"
        if f["grant_type"] == "authorization_code":
            challenge = self.challenges.pop(f["code"], None)
            verifier_hash = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            if challenge is None or challenge != verifier_hash:
                return httpx.Response(400, json={"error": "invalid_grant"})
            body = {
                "access_token": "ya29.access",
                "expires_in": 3599,
                "scope": self.granted_scopes,
                "token_type": "Bearer",
                "id_token": id_token(self.google_email),
            }
            if self.return_refresh_token:
                body["refresh_token"] = f"1//refresh-{self.google_email}"
            return httpx.Response(200, json=body)
        if f["grant_type"] == "refresh_token":
            if self.refresh_fails:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
            return httpx.Response(200, json={"access_token": "ya29.fresh", "expires_in": 3599, "token_type": "Bearer"})
        return httpx.Response(400, json={"error": "unsupported_grant_type"})

    def _gmail(self, request: httpx.Request) -> httpx.Response:
        self.gmail_calls += 1
        assert request.url.path == "/gmail/v1/users/me/messages/send"
        assert request.headers["authorization"] == "Bearer ya29.fresh"
        code = self.gmail_statuses.pop(0) if self.gmail_statuses else 200
        if code != 200:
            return httpx.Response(code, json={"error": {"code": code, "message": f"fake error {code}", "status": "ERR"}})
        raw = json.loads(request.content)["raw"]
        self.sent.append(message_from_bytes(base64.urlsafe_b64decode(raw), policy=policy.default))
        return httpx.Response(200, json={"id": f"msg-{len(self.sent)}", "threadId": "t", "labelIds": ["SENT"]})

    def _n8n(self, request: httpx.Request) -> httpx.Response:
        if self.n8n_down:
            raise httpx.ConnectError("connection refused", request=request)
        if request.headers.get("x-trigger-secret") != "test-trigger-secret":
            return httpx.Response(403, text="Authorization data is wrong!")
        self.triggers.append((dict(request.headers), json.loads(request.content)))
        if self.n8n_status != 202:
            return httpx.Response(self.n8n_status, json={"message": "nope"})
        return httpx.Response(202, json={"accepted": True, "execution_id": str(100 + len(self.triggers))})

    # --- acting as n8n calling back -------------------------------------------------

    def last_trigger(self) -> dict:
        return self.triggers[-1][1]

    @staticmethod
    def callback(client, payload: dict, body: dict, secret: str = "test-callback-secret", token: str | None = None):
        path = urlparse(payload["callback_url"]).path
        headers = {"X-N8N-Secret": secret, "X-Callback-Token": token if token is not None else payload["callback_token"]}
        return client.post(path, json=body, headers=headers)


def make_customer(name: str | None = None) -> tuple[uuid.UUID, dict]:
    from app.crud.customers import create_customer
    from app.db import engine

    with Session(engine) as s:
        c, key = create_customer(s, name or f"Customer {uuid.uuid4().hex[:8]}")
        return c.id, {"X-API-Key": key}


def job_request(**over) -> dict:
    body = {
        "company": {"name": "Acme CRM", "website": "acme.example"},
        "competitors": [{"name": "Rival One", "website": "https://rival1.example"}, {"name": "Rival Two"}],
        "priorities": ["pricing", "features"],
    }
    body.update(over)
    return body


def sample_result() -> dict:
    """A result in the shape n8n/code/validate_result.js produces."""
    names = ["Acme CRM", "Rival One", "Rival Two"]
    src = {n: f"https://{n.split()[0].lower()}{i}.example/pricing" for i, n in enumerate(names)}
    return {
        "executive_summary": "Acme CRM is cheaper than both rivals but trails Rival One on integrations.",
        "profiles": [
            {"name": n, "role": "customer" if i == 0 else "competitor", "website": f"https://{n.split()[0].lower()}.example/",
             "summary": f"{n} sells CRM software.", "facts": [{"dimension": "pricing", "claim": f"{n} costs ${25 + i * 10}/user/month", "source_url": src[n]}]}
            for i, n in enumerate(names)
        ],
        "comparison": [
            {"dimension": "pricing", "values": {n: {"value": f"${25 + i * 10}/user/month", "status": "sourced", "source_urls": [src[n]]} for i, n in enumerate(names)}},
            {"dimension": "features", "values": {n: {"value": "Not found in sources", "status": "unavailable", "source_urls": []} for n in names}},
        ],
        "differentiators": [{"company": "Rival One", "point": "300+ integrations", "source_urls": [src["Rival One"]]}],
        "strengths_weaknesses": [{"company": n, "strengths": ["Price"], "weaknesses": []} for n in names],
        "opportunities": [{"text": "Mid-market buyers want simpler pricing", "basis": "interpretation", "source_urls": []}],
        "threats": [{"text": "Rival One bundles AI features", "basis": "evidence", "source_urls": [src["Rival One"]]}],
        "recommendations": [{"priority": 1, "action": "Publish an integrations roadmap", "rationale": "Closes the main gap.", "basis": "interpretation"}],
        "sources": [{"url": u, "kind": "page", "company": n, "fetched_at": "2026-12-18T08:00:00Z", "ok": True, "status": 200} for n, u in src.items()],
        "market_perspective": "Acme CRM and Rival One both sell across North America and Europe; Rival Two sells mainly in India.",
        "markets": [
            {"company": "Acme CRM", "role": "customer", "hq_country": "United States", "regions": ["North America", "Europe"], "market_scope": "multi_region", "source_urls": [src["Acme CRM"]]},
            {"company": "Rival One", "role": "competitor", "hq_country": "Germany", "regions": ["Europe"], "market_scope": "multi_region", "source_urls": [src["Rival One"]]},
            {"company": "Rival Two", "role": "competitor", "hq_country": "", "regions": [], "market_scope": "unknown", "source_urls": []},
        ],
        "pricing": {
            "currency": "USD",
            "basis": "customer_pricing",
            "fx": {"provider": "Frankfurter (European Central Bank reference rates)", "date": "2026-12-17", "rates_to_report_currency": {"INR": 0.011111}, "error": None},
            "unconverted": ["XYZ"],
            "points": [
                {"company": "Acme CRM", "plan": "Starter", "amount": 25, "currency": "USD", "period": "month", "per_user": True, "source_url": src["Acme CRM"], "converted_amount": 25, "converted_monthly": 25},
                {"company": "Rival Two", "plan": "Growth", "amount": 12000, "currency": "INR", "period": "year", "per_user": True, "source_url": src["Rival Two"], "converted_amount": 133.33, "converted_monthly": 11.11},
                {"company": "Rival Two", "plan": "Local", "amount": 50, "currency": "XYZ", "period": "month", "per_user": False, "source_url": src["Rival Two"], "converted_amount": None, "converted_monthly": None},
            ],
        },
        "limitations": ["Features pages could not be fetched."],
        "meta": {"model": "global.anthropic.claude-opus-5-5", "generated_at": "2026-12-18T08:05:00Z", "usage": {"input_tokens": 1, "output_tokens": 1}},
    }
