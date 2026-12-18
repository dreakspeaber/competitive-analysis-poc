import os
import tempfile

from cryptography.fernet import Fernet

# Point the app at a throwaway database, key and fake endpoints before any app module is imported.
# Environment variables win over .env, so a developer's real secrets never reach the tests.
_db_dir = tempfile.mkdtemp()
os.environ.update({
    "DATABASE_URL": f"sqlite:///{os.path.join(_db_dir, 'test.db')}",
    "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "GOOGLE_CLIENT_ID": "test-client.apps.googleusercontent.com",
    "GOOGLE_CLIENT_SECRET": "test-client-secret",
    "GOOGLE_REDIRECT_URI": "http://testserver/oauth/google/callback",
    "N8N_WEBHOOK_URL": "http://n8n.test/webhook/competitive-analysis",
    "N8N_TRIGGER_SECRET": "test-trigger-secret",
    "N8N_CALLBACK_SECRET": "test-callback-secret",
    "CALLBACK_BASE_URL": "http://testserver",
    "WATCHDOG_INTERVAL_SECONDS": "0",
    "GMAIL_RETRY_BASE_SECONDS": "0",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from tests.fakes import FakeWorld  # noqa: E402


@pytest.fixture
def world(monkeypatch) -> FakeWorld:
    """Fake Google (OAuth + Gmail) and fake n8n, wired in place of every outbound HTTP call."""
    import httpx

    from app.services import http

    fake = FakeWorld()
    monkeypatch.setattr(http, "client", lambda timeout=15.0: httpx.Client(transport=httpx.MockTransport(fake.handle)))
    return fake


@pytest.fixture
def client(world) -> TestClient:
    from app.main import app

    with TestClient(app) as c:
        yield c
