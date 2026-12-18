"""Step 3: creating jobs, triggering n8n, and the n8n callbacks."""

from datetime import timedelta

import pytest
from sqlmodel import Session

from app.db import engine
from app.models import Job, utcnow
from tests.fakes import job_request, make_customer, sample_result


def start(client, h, **over):
    resp = client.post("/jobs", json=job_request(**over), headers=h)
    assert resp.status_code == 202, resp.text
    return resp.json()


@pytest.mark.parametrize(
    "over",
    [
        {"competitors": [{"name": "Only One"}]},
        {"competitors": [{"name": "A"}, {"name": "B"}, {"name": "C"}]},
        {"competitors": [{"name": "acme crm"}, {"name": "Rival"}]},
        {"priorities": ["price"]},
        {"company": {"name": "  "}},
        {"company": {"name": "Acme", "website": "javascript://x.y"}},
        {"recipient_email": "not-an-email"},
        {"recipient_email": "a@b.example\r\nBcc: victim@x.example"},
        {"customer_id": "someone-else"},
        {"currency": "dollars"},
        {"currency": "US"},
    ],
)
def test_bad_requests_are_rejected(client, world, over):
    _, h = make_customer()
    assert client.post("/jobs", json=job_request(**over), headers=h).status_code == 422
    assert world.triggers == []


def test_create_triggers_n8n_with_the_contract_payload(client, world):
    _, h = make_customer()
    job = start(client, h)
    assert job["status"] == "queued" and job["n8n_execution_id"] == "101"
    headers, payload = world.triggers[0]
    assert headers["x-trigger-secret"] == "test-trigger-secret"
    assert payload["job_id"] == job["id"]
    assert payload["callback_url"] == f"http://testserver/internal/n8n/jobs/{job['id']}/events"
    assert len(payload["callback_token"]) >= 40
    assert payload["company"] == {"name": "Acme CRM", "website": "acme.example"}
    assert payload["competitors"] == [{"name": "Rival One", "website": "https://rival1.example"}, {"name": "Rival Two", "website": None}]
    assert payload["priorities"] == ["pricing", "features"]
    assert "currency" not in payload, "no currency: n8n uses the customer's own pricing currency"


def test_report_currency_reaches_n8n_upper_cased(client, world):
    _, h = make_customer()
    job = start(client, h, currency=" eur ")
    assert job["request"]["currency"] == "EUR"
    assert world.triggers[0][1]["currency"] == "EUR"
    assert "callback_token" not in str(job)  # never handed back to the API caller


@pytest.mark.parametrize(
    ("setup", "code"),
    [({"n8n_down": True}, "n8n_unreachable"), ({"n8n_status": 404}, "n8n_workflow_inactive"), ({"n8n_status": 500}, "n8n_error")],
)
def test_trigger_failures_fail_the_job(client, world, setup, code):
    _, h = make_customer()
    for k, v in setup.items():
        setattr(world, k, v)
    job = start(client, h)
    assert job["status"] == "failed" and job["error_code"] == code and job["finished_at"]


def test_wrong_trigger_secret_is_reported(client, world, monkeypatch):
    from app.config import settings
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "n8n_trigger_secret", SecretStr("wrong"))
    _, h = make_customer()
    assert start(client, h)["error_code"] == "n8n_auth"


def test_send_on_complete_needs_gmail(client, world):
    _, h = make_customer()
    resp = client.post("/jobs", json=job_request(send_on_complete=True), headers=h)
    assert resp.status_code == 409 and world.triggers == []


def test_happy_path_running_then_completed(client, world):
    _, h = make_customer()
    job = start(client, h)
    p = world.last_trigger()
    assert world.callback(client, p, {"event": "running", "execution_id": "101"}).json() == {"status": "running"}
    assert world.callback(client, p, {"event": "running", "execution_id": "101"}).status_code == 200  # retries are harmless
    got = client.get(f"/jobs/{job['id']}", headers=h).json()
    assert got["status"] == "running" and got["started_at"] and not got["has_result"]
    assert client.get(f"/jobs/{job['id']}/report", headers=h).status_code == 409

    done = world.callback(client, p, {"event": "completed", "execution_id": "101", "model": "global.anthropic.claude-opus-5-5", "result": sample_result()})
    assert done.json() == {"status": "completed"}
    got = client.get(f"/jobs/{job['id']}", headers=h).json()
    assert got["status"] == "completed" and got["has_result"] and got["model"] == "global.anthropic.claude-opus-5-5"
    assert got["emails"] == []  # send_on_complete was off
    assert client.get(f"/jobs/{job['id']}/result", headers=h).json()["executive_summary"].startswith("Acme CRM")
    assert "Rival One" in client.get(f"/jobs/{job['id']}/report", headers=h).text
    assert client.get(f"/jobs/{job['id']}/report?format=text", headers=h).text.startswith("Competitive analysis: Acme CRM")
    # finished: the token is spent
    assert world.callback(client, p, {"event": "failed", "error_code": "llm_error"}).status_code == 409


def test_completed_can_arrive_without_running(client, world):
    _, h = make_customer()
    job = start(client, h)
    world.callback(client, world.last_trigger(), {"event": "completed", "result": sample_result()})
    got = client.get(f"/jobs/{job['id']}", headers=h).json()
    assert got["status"] == "completed" and got["started_at"] and got["model"] == "global.anthropic.claude-opus-5-5"


def test_failed_event(client, world):
    _, h = make_customer()
    job = start(client, h)
    world.callback(client, world.last_trigger(), {"event": "failed", "execution_id": "101", "error_code": "research_failed", "error_message": "every search failed"})
    got = client.get(f"/jobs/{job['id']}", headers=h).json()
    assert (got["status"], got["error_code"], got["error_message"]) == ("failed", "research_failed", "every search failed")


def test_result_without_a_comparison_fails_the_job(client, world):
    _, h = make_customer()
    job = start(client, h)
    bad = sample_result()
    bad["comparison"] = []
    world.callback(client, world.last_trigger(), {"event": "completed", "result": bad})
    got = client.get(f"/jobs/{job['id']}", headers=h).json()
    assert got["status"] == "failed" and got["error_code"] == "invalid_result"


def test_callback_authentication(client, world):
    _, h = make_customer()
    job = start(client, h)
    p = world.last_trigger()
    other = start(client, h)
    p_other = world.last_trigger()
    running = {"event": "running"}
    assert world.callback(client, p, running, secret="wrong").status_code == 401
    assert world.callback(client, p, running, token="wrong").status_code == 401
    assert world.callback(client, p, running, token=p_other["callback_token"]).status_code == 401  # another job's token
    assert client.post(f"/internal/n8n/jobs/{job['id']}/events", json=running).status_code == 401  # no headers
    unknown = dict(p, callback_url="http://testserver/internal/n8n/jobs/00000000-0000-4000-8000-000000000000/events")
    assert world.callback(client, unknown, running).status_code == 404
    assert world.callback(client, p, {"event": "exploded"}).status_code == 422
    assert client.get(f"/jobs/{job['id']}", headers=h).json()["status"] == "queued"
    assert client.get(f"/jobs/{other['id']}", headers=h).json()["status"] == "queued"


def test_expired_callback_token_is_refused(client, world):
    _, h = make_customer()
    job = start(client, h)
    with Session(engine) as s:
        row = s.get(Job, __import__("uuid").UUID(job["id"]))
        row.callback_token_expires_at = utcnow() - timedelta(seconds=1)
        s.add(row)
        s.commit()
    assert world.callback(client, world.last_trigger(), {"event": "running"}).status_code == 401


def test_customers_only_see_their_own_jobs(client, world):
    _, ha = make_customer()
    _, hb = make_customer()
    job = start(client, ha)
    world.callback(client, world.last_trigger(), {"event": "completed", "result": sample_result()})
    for path in ("", "/result", "/report"):
        assert client.get(f"/jobs/{job['id']}{path}", headers=hb).status_code == 404
    assert client.post(f"/jobs/{job['id']}/send", headers=hb).status_code in (404, 409)
    assert client.get("/jobs", headers=hb).json() == []
    assert [j["id"] for j in client.get("/jobs", headers=ha).json()] == [job["id"]]
    assert client.get("/jobs", headers={"X-API-Key": "nope"}).status_code == 401
