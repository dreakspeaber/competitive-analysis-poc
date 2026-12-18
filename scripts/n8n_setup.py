"""Load the competitive analysis workflow and its four credentials into the local n8n, then publish it.

Run from the project root, with n8n up:

    python -m scripts.n8n_setup

It works on the n8n container named by N8N_CONTAINER in .env (an n8n you already run), or, if that
is empty, on the service in n8n/docker-compose.yml. N8N_HOST and N8N_PORT say where n8n answers.

It reads the secrets from .env and hands them to n8n's CLI over stdin, so they are never
printed, passed as command-line arguments or written to the repo. Safe to run again: the
credentials and workflow keep fixed IDs and are overwritten in place.
"""

import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.config import settings

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ["docker", "compose", "--env-file", str(ROOT / ".env"), "-f", str(ROOT / "n8n" / "docker-compose.yml")]
WORKFLOW_FILE = ROOT / "n8n" / "competitive-analysis.workflow.json"
WORKFLOW_ID = "compAnalysisWf01"

# IDs and names must match n8n/build_workflow.mjs.
CREDENTIALS = [
    ("trigSecretCred01", "Trigger secret", "X-Trigger-Secret", lambda: settings.n8n_trigger_secret, ""),
    ("callbackCred0001", "Callback secret", "X-N8N-Secret", lambda: settings.n8n_callback_secret, ""),
    ("serperApiCred001", "Serper", "X-API-KEY", lambda: settings.serper_api_key, ""),
    ("bedrockApiCred01", "Bedrock API key", "Authorization", lambda: settings.aws_bearer_token_bedrock, "Bearer "),
]


def target() -> str:
    return f"container '{settings.n8n_container}'" if settings.n8n_container else "the docker compose service"


def exec_in_n8n(script: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    if settings.n8n_container:
        cmd = ["docker", "exec", "-i", settings.n8n_container, "sh", "-c", script]
    else:
        cmd = [*COMPOSE, "exec", "-T", "n8n", "sh", "-c", script]
    return subprocess.run(cmd, input=stdin, text=True, capture_output=True)


def n8n_is_running() -> bool:
    if settings.n8n_container:
        r = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", settings.n8n_container], capture_output=True, text=True)
        return r.stdout.strip() == "true"
    r = subprocess.run([*COMPOSE, "ps", "--status", "running", "-q", "n8n"], capture_output=True, text=True)
    return bool(r.stdout.strip())


def restart_n8n() -> None:
    cmd = ["docker", "restart", settings.n8n_container] if settings.n8n_container else [*COMPOSE, "restart", "n8n"]
    subprocess.run(cmd, check=True, capture_output=True)


def check(result: subprocess.CompletedProcess, step: str) -> None:
    if result.returncode != 0:
        # n8n's CLI output names files and IDs, never credential values.
        sys.exit(f"{step} failed:\n{result.stdout[-1500:]}{result.stderr[-1500:]}")


def credentials_payload() -> tuple[str, list[str]]:
    """The credentials that have a value in .env, as n8n import JSON, and the names of those still missing."""
    creds, missing = [], []
    for cred_id, name, header, secret, prefix in CREDENTIALS:
        value = secret().get_secret_value()
        if not value or value == "change-me":
            missing.append(name)
            continue
        creds.append({
            "id": cred_id,
            "name": name,
            "type": "httpHeaderAuth",
            "data": {"name": header, "value": prefix + value},
        })
    return json.dumps(creds), missing


def workflow_payload() -> str:
    workflow = json.loads(WORKFLOW_FILE.read_text())
    if not re.fullmatch(r"[a-z]{2}-[a-z]+-\d", settings.aws_region):
        sys.exit("AWS_REGION in .env does not look like a region, e.g. us-east-1")
    for node in workflow["nodes"]:
        if node["name"] == "Config":
            node["parameters"]["jsCode"] = re.sub(
                r"awsRegion: '[^']*'", f"awsRegion: '{settings.aws_region}'", node["parameters"]["jsCode"]
            )
    return json.dumps(workflow)


def wait_for_n8n(timeout: float = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{settings.n8n_base_url}/healthz", timeout=3):
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            time.sleep(2)
    sys.exit(f"n8n did not come back on {settings.n8n_base_url}")


def webhook_rejects_missing_secret() -> bool:
    request = urllib.request.Request(
        settings.n8n_webhook_url, data=b"{}", method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        urllib.request.urlopen(request, timeout=10)
    except urllib.error.HTTPError as err:
        return err.code in (401, 403)
    return False


def main() -> None:
    if not n8n_is_running():
        if settings.n8n_container:
            sys.exit(f"Container '{settings.n8n_container}' is not running (N8N_CONTAINER in .env)")
        sys.exit("n8n is not running. Start it with: docker compose --env-file .env -f n8n/docker-compose.yml up -d")
    print(f"Using n8n in {target()} at {settings.n8n_base_url}")

    temp = "umask 077; f=$(mktemp); cat > \"$f\"; {cmd} --input=\"$f\"; rc=$?; rm -f \"$f\"; exit $rc"
    payload, missing = credentials_payload()
    if len(missing) == len(CREDENTIALS):
        sys.exit("No credential values found in .env")
    check(exec_in_n8n(temp.format(cmd="n8n import:credentials"), payload), "Importing credentials")
    print("Credentials imported: " + ", ".join(n for _, n, *_ in CREDENTIALS if n not in missing))
    if missing:
        print("Not in .env yet, so skipped: " + ", ".join(missing) + ". Add them and run this again.")

    exec_in_n8n(f"n8n unpublish:workflow --id={WORKFLOW_ID}")  # fails harmlessly on the first run
    check(exec_in_n8n(temp.format(cmd="n8n import:workflow"), workflow_payload()), "Importing the workflow")
    check(exec_in_n8n(f"n8n publish:workflow --id={WORKFLOW_ID}"), "Publishing the workflow")
    print(f"Workflow imported and published (region {settings.aws_region})")

    restart_n8n()  # a running n8n only picks up CLI-published workflows on start
    wait_for_n8n()
    if webhook_rejects_missing_secret():
        print(f"OK: {settings.n8n_webhook_url} is live and rejects calls without X-Trigger-Secret")
    else:
        sys.exit("The webhook did not answer 401/403 without the secret. Check the workflow in the n8n UI.")


if __name__ == "__main__":
    main()
