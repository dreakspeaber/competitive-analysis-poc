"""Checks on the exported n8n workflow: no secrets, and settings that match the backend."""

import json
import re
from pathlib import Path

from app.config import settings

WORKFLOW = json.loads((Path(__file__).resolve().parent.parent / "n8n" / "competitive-analysis.workflow.json").read_text())
NODES = {n["name"]: n for n in WORKFLOW["nodes"]}


def test_export_holds_no_secret_values():
    text = json.dumps(WORKFLOW)
    assert "ABSK" not in text  # Bedrock API keys start with this
    assert not re.search(r"\b[0-9a-f]{40}\b", text)  # Serper keys are 40 hex characters
    assert not re.search(r"Bearer [A-Za-z0-9+/=_-]{20,}", text)
    for node in WORKFLOW["nodes"]:
        for cred in node.get("credentials", {}).values():
            assert set(cred) == {"id", "name"}, node["name"]


def test_webhook_matches_backend_settings_and_requires_header_auth():
    hook = NODES["Webhook"]
    assert settings.n8n_webhook_url.endswith("/webhook/" + hook["parameters"]["path"])
    assert hook["parameters"]["authentication"] == "headerAuth"
    assert hook["parameters"]["responseMode"] == "responseNode"
    assert NODES["Respond 202"]["parameters"]["options"]["responseCode"] == 202


def test_callbacks_send_both_secrets():
    for name in ("Callback: running", "Callback: completed", "Callback: failed"):
        params = NODES[name]["parameters"]
        assert NODES[name]["credentials"]["httpHeaderAuth"]["name"] == "Callback secret"
        headers = {h["name"] for h in params["headerParameters"]["parameters"]}
        assert headers == {"X-Callback-Token"}


def test_workflow_ends_before_the_backend_watchdog():
    assert WORKFLOW["settings"]["executionTimeout"] < settings.stale_job_minutes * 60
    assert WORKFLOW["active"] is False


def test_setup_switches_llm_nodes_to_iam_signing(monkeypatch):
    from scripts import n8n_setup

    monkeypatch.setattr(settings, "bedrock_auth", "iam")
    monkeypatch.setattr(settings, "aws_region", "ap-south-1")
    monkeypatch.setattr(settings, "bedrock_model_id", "global.anthropic.claude-opus-4-6-v1")
    nodes = {n["name"]: n for n in json.loads(n8n_setup.workflow_payload())["nodes"]}
    for name in ("LLM pass 1", "LLM pass 2"):
        assert nodes[name]["parameters"]["authentication"] == "predefinedCredentialType"
        assert nodes[name]["parameters"]["nodeCredentialType"] == "aws"
        assert nodes[name]["credentials"] == {"aws": {"id": "awsIamCred000001", "name": "AWS IAM (Bedrock)"}}
    config = nodes["Config"]["parameters"]["jsCode"]
    assert "awsRegion: 'ap-south-1'" in config and "runtimeModelId: 'global.anthropic.claude-opus-4-6-v1'" in config
    assert "'content-type': 'application/json'" in config  # n8n's SigV4 signer defaults to form encoding


def test_setup_keeps_api_key_auth_by_default(monkeypatch):
    from scripts import n8n_setup

    monkeypatch.setattr(settings, "bedrock_auth", "api_key")
    nodes = {n["name"]: n for n in json.loads(n8n_setup.workflow_payload())["nodes"]}
    assert nodes["LLM pass 1"]["credentials"]["httpHeaderAuth"]["name"] == "Bedrock API key"
