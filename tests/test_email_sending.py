"""Step 5: sending the report from the customer's own Gmail."""

from tests.fakes import job_request, make_customer, sample_result
from tests.test_gmail_connect import connect


def completed_job(client, world, h, **over):
    job = client.post("/jobs", json=job_request(**over), headers=h).json()
    p = world.last_trigger()
    world.callback(client, p, {"event": "running"})
    world.callback(client, p, {"event": "completed", "result": sample_result()})
    return job, p


def test_end_to_end_send_on_complete(client, world):
    """Connect Gmail, start a job, n8n finishes, the report goes out from the customer's address."""
    _, h = make_customer()
    connect(client, world, h)
    job, p = completed_job(client, world, h, recipient_email="ceo@acme.example", send_on_complete=True)

    got = client.get(f"/jobs/{job['id']}", headers=h).json()
    assert got["status"] == "completed"
    [email] = got["emails"]
    assert email["status"] == "sent" and email["gmail_message_id"] == "msg-1"
    assert email["sender_email"] == "owner-a@gmail.example" and email["recipient_email"] == "ceo@acme.example"

    [msg] = world.sent
    assert msg["From"] == "owner-a@gmail.example" and msg["To"] == "ceo@acme.example"
    assert msg["Subject"] == "Competitive analysis: Acme CRM vs Rival One and Rival Two"
    assert msg.get_content_type() == "multipart/alternative"
    assert "Executive summary" in msg.get_body(("html",)).get_content()
    assert "EXECUTIVE SUMMARY" in msg.get_body(("plain",)).get_content()

    # n8n retrying "completed" must not send a second email
    assert world.callback(client, p, {"event": "completed", "result": sample_result()}).status_code == 409
    assert len(world.sent) == 1


def test_recipient_must_be_given_and_differ_from_the_sender(client, world):
    _, h = make_customer()
    connect(client, world, h)
    # auto-send needs a recipient; the sender's own address is never used as one
    r = client.post("/jobs", json=job_request(send_on_complete=True, recipient_email=None), headers=h)
    assert r.status_code == 422 and "recipient_email" in r.text
    r = client.post("/jobs", json=job_request(recipient_email="Owner-A@gmail.example"), headers=h)
    assert r.status_code == 422 and "different address" in r.text

    job, _ = completed_job(client, world, h, recipient_email=None)
    assert job["recipient_email"] is None
    r = client.post(f"/jobs/{job['id']}/send", headers=h)
    assert r.status_code == 422 and "recipient_email" in r.text
    r = client.post(f"/jobs/{job['id']}/send", json={"recipient_email": "owner-a@gmail.example"}, headers=h)
    assert r.status_code == 422 and "different address" in r.text
    assert world.sent == []
    assert client.get(f"/jobs/{job['id']}", headers=h).json()["emails"] == []


def test_manual_send_and_resend_to_another_recipient(client, world):
    _, h = make_customer()
    connect(client, world, h)
    job, _ = completed_job(client, world, h, recipient_email="ceo@acme.example")
    assert world.sent == []
    r1 = client.post(f"/jobs/{job['id']}/send", headers=h)
    r2 = client.post(f"/jobs/{job['id']}/send", json={"recipient_email": "board@acme.example"}, headers=h)
    assert r1.status_code == r2.status_code == 201
    assert [m["To"] for m in world.sent] == ["ceo@acme.example", "board@acme.example"]
    assert len(client.get(f"/jobs/{job['id']}", headers=h).json()["emails"]) == 2


def test_cannot_send_before_completion_or_without_gmail(client, world):
    _, h = make_customer()
    job = client.post("/jobs", json=job_request(), headers=h).json()
    assert client.post(f"/jobs/{job['id']}/send", headers=h).status_code == 409  # no Gmail
    connect(client, world, h)
    assert client.post(f"/jobs/{job['id']}/send", headers=h).status_code == 409  # not completed
    assert world.gmail_calls == 0


def test_revoked_grant_fails_the_email_and_disconnects(client, world):
    _, h = make_customer()
    connect(client, world, h)
    world.refresh_fails = True
    job, _ = completed_job(client, world, h, send_on_complete=True)
    [email] = client.get(f"/jobs/{job['id']}", headers=h).json()["emails"]
    assert email["status"] == "failed" and email["error_code"] == "gmail_auth_revoked"
    assert client.get("/me", headers=h).json()["sender_email"] is None
    assert client.get("/me/email-account", headers=h).json()["status"] == "revoked"
    assert world.gmail_calls == 0


def test_gmail_outage_is_retried(client, world):
    _, h = make_customer()
    connect(client, world, h)
    job, _ = completed_job(client, world, h)
    world.gmail_statuses = [503, 429]
    assert client.post(f"/jobs/{job['id']}/send", headers=h).json()["status"] == "sent"
    assert world.gmail_calls == 3

    world.gmail_statuses = [503, 503, 503]
    email = client.post(f"/jobs/{job['id']}/send", headers=h).json()
    assert email["status"] == "failed" and email["error_code"] == "gmail_unavailable"


def test_gmail_forbidden_is_not_retried(client, world):
    _, h = make_customer()
    connect(client, world, h)
    job, _ = completed_job(client, world, h)
    world.gmail_statuses = [403]
    email = client.post(f"/jobs/{job['id']}/send", headers=h).json()
    assert email["status"] == "failed" and email["error_code"] == "gmail_forbidden"
    assert world.gmail_calls == 1
    assert client.get("/me/email-account", headers=h).json()["status"] == "error"


def test_disconnecting_between_start_and_finish(client, world):
    _, h = make_customer()
    connect(client, world, h)
    job = client.post("/jobs", json=job_request(send_on_complete=True), headers=h).json()
    client.delete("/me/email-account", headers=h)
    world.callback(client, world.last_trigger(), {"event": "completed", "result": sample_result()})
    [email] = client.get(f"/jobs/{job['id']}", headers=h).json()["emails"]
    assert email["status"] == "failed" and email["error_code"] == "gmail_not_connected"
    assert world.sent == []
