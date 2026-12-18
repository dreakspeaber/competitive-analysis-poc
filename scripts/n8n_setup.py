"""Load the competitive analysis workflow and its four credentials into the local n8n, then publish it.

Run from the project root, with n8n up:

    python -m scripts.n8n_setup                  # load credentials, import and publish the workflow
    python -m scripts.n8n_setup --check-bedrock  # one Claude call through n8n's own LLM node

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
AWS_IAM_CREDENTIAL = {"id": "awsIamCred000001", "name": "AWS IAM (Bedrock)"}
LLM_NODES = ("LLM pass 1", "LLM pass 2")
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


def use_iam() -> bool:
    if settings.bedrock_auth not in ("api_key", "iam"):
        sys.exit('BEDROCK_AUTH in .env must be "api_key" or "iam"')
    return settings.bedrock_auth == "iam"


def aws_iam_credential() -> dict:
    """The AWS_PROFILE keys, read with the AWS CLI. They go to n8n over stdin only."""
    r = subprocess.run(
        ["aws", "configure", "export-credentials", "--profile", settings.aws_profile, "--format", "process"],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        sys.exit(f"Could not read AWS profile '{settings.aws_profile}' (aws configure export-credentials failed)")
    keys = json.loads(r.stdout)
    if keys.get("Expiration"):
        print(f"Warning: profile '{settings.aws_profile}' has temporary keys (expire {keys['Expiration']}); run this again after they do.")
    data = {
        "region": settings.aws_region,
        "accessKeyId": keys["AccessKeyId"],
        "secretAccessKey": keys["SecretAccessKey"],
        "temporaryCredentials": bool(keys.get("SessionToken")),
    }
    if keys.get("SessionToken"):
        data["sessionToken"] = keys["SessionToken"]
    return {**AWS_IAM_CREDENTIAL, "type": "aws", "data": data}


def credentials_payload() -> tuple[str, list[str], list[str]]:
    """n8n import JSON for every credential, plus the names loaded and the names left as placeholders.

    n8n will not publish a workflow whose credentials do not exist, so a missing key is loaded as a
    placeholder: the workflow goes live, and the step that needs the key fails with a clear error.
    """
    creds, loaded, placeholders = [], [], []
    for cred_id, name, header, secret, prefix in CREDENTIALS:
        if name == "Bedrock API key" and use_iam():
            continue
        value = secret().get_secret_value()
        if not value or value == "change-me":
            if name in ("Trigger secret", "Callback secret"):
                sys.exit(f"{name} is not set in .env; the backend and n8n must share it")
            placeholders.append(name)
            value = "missing-set-it-in-.env"
        else:
            loaded.append(name)
        creds.append({
            "id": cred_id,
            "name": name,
            "type": "httpHeaderAuth",
            "data": {"name": header, "value": prefix + value},
        })
    if use_iam():
        creds.append(aws_iam_credential())
        loaded.append(f"{AWS_IAM_CREDENTIAL['name']} (profile {settings.aws_profile})")
    return json.dumps(creds), loaded, placeholders


def workflow_payload() -> str:
    workflow = json.loads(WORKFLOW_FILE.read_text())
    if not re.fullmatch(r"[a-z]{2}-[a-z]+-\d", settings.aws_region):
        sys.exit("AWS_REGION in .env does not look like a region, e.g. us-east-1")
    for node in workflow["nodes"]:
        if node["name"] == "Config":
            node["parameters"]["jsCode"] = re.sub(
                r"awsRegion: '[^']*'", f"awsRegion: '{settings.aws_region}'", node["parameters"]["jsCode"]
            )
            if not re.fullmatch(r"[a-z0-9.:-]+", settings.bedrock_model_id):
                sys.exit("BEDROCK_MODEL_ID in .env does not look like a model ID")
            node["parameters"]["jsCode"] = re.sub(
                r"runtimeModelId: '[^']*'", f"runtimeModelId: '{settings.bedrock_model_id}'", node["parameters"]["jsCode"]
            )
        if node["name"] in LLM_NODES and use_iam():
            # Sign with SigV4 instead of the Bedrock API key; n8n signs bedrock-runtime hosts as "bedrock".
            params = node["parameters"]
            params["authentication"] = "predefinedCredentialType"
            params["nodeCredentialType"] = "aws"
            params.pop("genericAuthType", None)
            node["credentials"] = {"aws": dict(AWS_IAM_CREDENTIAL)}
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


def webhook_rejects_missing_secret(timeout: float = 60) -> bool:
    """n8n answers /healthz before it registers webhooks, so wait for the webhook itself."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        request = urllib.request.Request(
            settings.n8n_webhook_url, data=b"{}", method="POST", headers={"Content-Type": "application/json"}
        )
        try:
            urllib.request.urlopen(request, timeout=10)
            return False  # accepted without the secret
        except urllib.error.HTTPError as err:
            if err.code in (401, 403):
                return True
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(2)
    return False


CHECK_WORKFLOW_ID = "bedrockCheckWf01"
CHECK_REQUEST = """
const cfg = %s;
return [{ json: {
  url: `https://bedrock-runtime.${cfg.region}.amazonaws.com/model/${encodeURIComponent(cfg.model)}/invoke`,
  headers: { accept: 'application/json', 'content-type': 'application/json' },
  body: {
    anthropic_version: 'bedrock-2023-05-31',
    max_tokens: 1000,
    messages: [{ role: 'user', content: 'Reply with ok set to true.' }],
    output_config: { effort: 'low', format: { type: 'json_schema', schema: {
      type: 'object', properties: { ok: { type: 'boolean' } }, required: ['ok'], additionalProperties: false } } },
  },
} }];
"""


def check_bedrock(temp: str) -> None:
    """Runs the main workflow's own LLM node once, through n8n, with the same credential and settings."""
    workflow = json.loads(workflow_payload())
    llm = next(n for n in workflow["nodes"] if n["name"] == "LLM pass 1")
    llm = {**llm, "name": "LLM call", "position": [440, 300], "onError": "stopWorkflow"}
    llm["parameters"] = {**llm["parameters"], "options": {"timeout": 60000}}
    llm.pop("retryOnFail", None)
    cfg = json.dumps({"region": settings.aws_region, "model": settings.bedrock_model_id})
    check_wf = {
        "id": CHECK_WORKFLOW_ID,
        "name": "Competitive analysis: Bedrock check",
        "nodes": [
            {"parameters": {}, "name": "Start", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1, "position": [0, 300]},
            {"parameters": {"jsCode": CHECK_REQUEST % cfg}, "name": "Request", "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [220, 300]},
            llm,
        ],
        "connections": {
            "Start": {"main": [[{"node": "Request", "type": "main", "index": 0}]]},
            "Request": {"main": [[{"node": "LLM call", "type": "main", "index": 0}]]},
        },
        "settings": {"executionOrder": "v1"},
        "active": False,
        "pinData": {},
    }
    check(exec_in_n8n(temp.format(cmd="n8n import:workflow"), json.dumps(check_wf)), "Importing the Bedrock check")
    # The running n8n holds the task broker port, so this one-off process uses another.
    r = exec_in_n8n(f"N8N_RUNNERS_BROKER_PORT=5690 n8n execute --id={CHECK_WORKFLOW_ID} --rawOutput")
    out = r.stdout
    text = ""
    try:
        data = json.loads(out[out.index("{"):] if "{" in out else "{}")
        runs = data.get("data", {}).get("resultData", {}).get("runData", {}).get("LLM call", [])
        resp = runs[0]["data"]["main"][0][0]["json"] if runs and runs[0].get("data") else {}
        text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
    except (ValueError, KeyError, IndexError, TypeError):
        pass
    if '"ok":true' in text.replace(" ", ""):
        print(f"OK: n8n called {settings.bedrock_model_id} in {settings.aws_region} ({settings.bedrock_auth} auth) and got {text}")
    else:
        tail = (out + r.stderr).replace(settings.aws_bearer_token_bedrock.get_secret_value() or "\0", "[redacted]")
        sys.exit("Bedrock check failed. n8n said:\n" + "\n".join(l for l in tail.splitlines() if "license SDK" not in l)[-2000:])


def main() -> None:
    if not n8n_is_running():
        if settings.n8n_container:
            sys.exit(f"Container '{settings.n8n_container}' is not running (N8N_CONTAINER in .env)")
        sys.exit("n8n is not running. Start it with: docker compose --env-file .env -f n8n/docker-compose.yml up -d")
    print(f"Using n8n in {target()} at {settings.n8n_base_url}")

    temp = "umask 077; f=$(mktemp); cat > \"$f\"; {cmd} --input=\"$f\"; rc=$?; rm -f \"$f\"; exit $rc"
    if "--check-bedrock" in sys.argv:
        check_bedrock(temp)
        return
    payload, loaded, placeholders = credentials_payload()
    check(exec_in_n8n(temp.format(cmd="n8n import:credentials"), payload), "Importing credentials")
    print("Credentials imported: " + ", ".join(loaded))
    if placeholders:
        print("PLACEHOLDER (not in .env yet): " + ", ".join(placeholders) + ". Runs fail at that step until you add it and run this again.")

    exec_in_n8n(f"n8n unpublish:workflow --id={WORKFLOW_ID}")  # fails harmlessly on the first run
    check(exec_in_n8n(temp.format(cmd="n8n import:workflow"), workflow_payload()), "Importing the workflow")
    check(exec_in_n8n(f"n8n publish:workflow --id={WORKFLOW_ID}"), "Publishing the workflow")
    print(f"Workflow imported and published (model {settings.bedrock_model_id}, region {settings.aws_region}, Bedrock auth {settings.bedrock_auth})")

    restart_n8n()  # a running n8n only picks up CLI-published workflows on start
    wait_for_n8n()
    if webhook_rejects_missing_secret():
        print(f"OK: {settings.n8n_webhook_url} is live and rejects calls without X-Trigger-Secret")
    else:
        sys.exit("The webhook did not answer 401/403 without the secret. Check the workflow in the n8n UI.")


if __name__ == "__main__":
    main()
