"""Load the competitive analysis workflow and its four credentials into the local n8n, then publish it.

Run from the project root, with n8n up (docker compose --env-file .env -f n8n/docker-compose.yml up -d):

    python -m scripts.n8n_setup

To use an n8n container you already run instead of the one in n8n/docker-compose.yml, name it,
either with N8N_CONTAINER in .env or on the command line:

    python -m scripts.n8n_setup --container n8n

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
from urllib.parse import urlsplit

from app.config import settings

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
COMPOSE = ["docker", "compose", "--env-file", str(ENV_FILE), "-f", str(ROOT / "n8n" / "docker-compose.yml")]
WORKFLOW_FILE = ROOT / "n8n" / "competitive-analysis.workflow.json"
WORKFLOW_ID = "compAnalysisWf01"

# IDs and names must match n8n/build_workflow.mjs.
CREDENTIALS = [
    ("trigSecretCred01", "Trigger secret", "X-Trigger-Secret", lambda: settings.n8n_trigger_secret, ""),
    ("callbackCred0001", "Callback secret", "X-N8N-Secret", lambda: settings.n8n_callback_secret, ""),
    ("serperApiCred001", "Serper", "X-API-KEY", lambda: settings.serper_api_key, ""),
    ("bedrockApiCred01", "Bedrock API key", "Authorization", lambda: settings.aws_bearer_token_bedrock, "Bearer "),
]


def container_name() -> str:
    """The existing container to use, from --container NAME or N8N_CONTAINER; empty means the compose service."""
    if "--container" in sys.argv:
        i = sys.argv.index("--container")
        if i + 1 >= len(sys.argv):
            sys.exit("--container needs a container name")
        return sys.argv[i + 1]
    return settings.n8n_container


def exec_in_n8n(script: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    name = container_name()
    target = ["docker", "exec", "-i", name] if name else [*COMPOSE, "exec", "-T", "n8n"]
    return subprocess.run([*target, "sh", "-c", script], input=stdin, text=True, capture_output=True)


def n8n_is_running() -> bool:
    name = container_name()
    if name:
        out = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name], capture_output=True, text=True)
        return out.stdout.strip() == "true"
    out = subprocess.run([*COMPOSE, "ps", "--status", "running", "-q", "n8n"], capture_output=True, text=True)
    return bool(out.stdout.strip())


def restart_n8n() -> None:
    name = container_name()
    cmd = ["docker", "restart", name] if name else [*COMPOSE, "restart", "n8n"]
    subprocess.run(cmd, check=True, capture_output=True)


def publish_workflow() -> subprocess.CompletedProcess:
    """n8n 2.x publishes; n8n 1.x has no publish command and activates instead."""
    result = exec_in_n8n(f"n8n publish:workflow --id={WORKFLOW_ID}")
    if result.returncode != 0 and "publish:workflow" in (result.stdout + result.stderr) and "not found" in (result.stdout + result.stderr).lower():
        result = exec_in_n8n(f"n8n update:workflow --id={WORKFLOW_ID} --active=true")
    return result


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


def n8n_base_url() -> str:
    """Base URL from N8N_WEBHOOK_URL, after checking it uses the port docker compose publishes."""
    hook = urlsplit(settings.n8n_webhook_url)
    if hook.port != settings.n8n_port:
        sys.exit(f"N8N_WEBHOOK_URL uses port {hook.port}, but N8N_PORT is {settings.n8n_port}. Make them match in .env")
    return f"{hook.scheme}://{hook.netloc}"


def wait_for_n8n(timeout: float = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{n8n_base_url()}/healthz", timeout=3):
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            time.sleep(2)
    sys.exit(f"n8n did not come back on {n8n_base_url()}")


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
    n8n_base_url()  # fail early if the port settings disagree
    if not n8n_is_running():
        if container_name():
            sys.exit(f"The container '{container_name()}' is not running. Start it with: docker start {container_name()}")
        sys.exit("n8n is not running. Start it with: docker compose --env-file .env -f n8n/docker-compose.yml up -d")
    version = exec_in_n8n("n8n --version")
    print(f"n8n {version.stdout.strip() or 'version unknown'} in " + (f"container '{container_name()}'" if container_name() else "the compose service"))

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
    check(publish_workflow(), "Publishing the workflow")
    print(f"Workflow imported and published (region {settings.aws_region})")

    # A running n8n registers webhooks for workflows published from the CLI only after a restart.
    if not webhook_rejects_missing_secret():
        print("Restarting n8n so it picks up the published workflow")
        restart_n8n()
        wait_for_n8n()
    if webhook_rejects_missing_secret():
        print(f"OK: {settings.n8n_webhook_url} is live and rejects calls without X-Trigger-Secret")
    else:
        sys.exit("The webhook did not answer 401/403 without the secret. Check the workflow in the n8n UI.")


if __name__ == "__main__":
    main()
