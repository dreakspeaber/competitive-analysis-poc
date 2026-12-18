"""Starting the shared n8n workflow for one job. The contract matches n8n/code/config.js."""

import uuid

import httpx

from app.config import settings
from app.services import http


class N8nTriggerError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def callback_url(job_id: uuid.UUID) -> str:
    return f"{settings.callback_base_url.rstrip('/')}/internal/n8n/jobs/{job_id}/events"


def trigger(job_id: uuid.UUID, request: dict, callback_token: str) -> str | None:
    """POST the job to the webhook. n8n answers 202 at once; returns its execution id."""
    payload = {
        "job_id": str(job_id),
        "callback_url": callback_url(job_id),
        "callback_token": callback_token,
        "company": request["company"],
        "competitors": request["competitors"],
        "priorities": request.get("priorities", []),
    }
    if request.get("currency"):
        payload["currency"] = request["currency"]
    headers = {"X-Trigger-Secret": settings.n8n_trigger_secret.get_secret_value()}
    try:
        with http.client(timeout=10) as c:
            resp = c.post(settings.n8n_webhook_url, json=payload, headers=headers)
    except httpx.HTTPError as err:
        raise N8nTriggerError("n8n_unreachable", f"Could not reach n8n: {type(err).__name__}") from None
    if resp.status_code in (401, 403):
        raise N8nTriggerError("n8n_auth", "n8n rejected the trigger secret")
    if resp.status_code == 404:
        raise N8nTriggerError("n8n_workflow_inactive", "The n8n workflow is not published (webhook not registered)")
    if resp.status_code not in (200, 202):
        raise N8nTriggerError("n8n_error", f"n8n answered {resp.status_code}")
    try:
        execution_id = resp.json().get("execution_id")
    except (ValueError, AttributeError):
        execution_id = None
    return str(execution_id) if execution_id else None
