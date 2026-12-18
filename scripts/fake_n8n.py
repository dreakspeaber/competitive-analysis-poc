"""A stand-in for the n8n workflow, for demos and local testing without Serper or Bedrock keys.

It speaks the same contract as n8n/competitive-analysis.workflow.json: checks X-Trigger-Secret,
answers 202, then calls back "running" and "completed" (or "failed" if the company name contains
"fail") with X-N8N-Secret and the job's X-Callback-Token. The report content is sample data.

    python -m scripts.fake_n8n --port 5679
    N8N_WEBHOOK_URL=http://localhost:5679/webhook/competitive-analysis CALLBACK_BASE_URL=http://localhost:8000 fastapi dev app/main.py
"""

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from app.config import settings
from app.crypto import secrets_match
from tests.fakes import sample_result

_executions = iter(range(1, 1_000_000))


def _call_back(payload: dict, execution_id: str, delay: float) -> None:
    headers = {
        "X-N8N-Secret": settings.n8n_callback_secret.get_secret_value(),
        "X-Callback-Token": payload["callback_token"],
    }
    names = [payload["company"]["name"], *(c["name"] for c in payload["competitors"])]
    result = sample_result()
    # Use the requested names so the report reads right.
    text = json.dumps(result)
    for old, new in zip(["Acme CRM", "Rival One", "Rival Two"], names):
        text = text.replace(old, new)
    events = [{"event": "running", "execution_id": execution_id}]
    if "fail" in names[0].lower():
        events.append({"event": "failed", "execution_id": execution_id, "error_code": "research_failed", "error_message": "fake failure"})
    else:
        events.append({"event": "completed", "execution_id": execution_id, "model": "fake-model", "result": json.loads(text)})
    for event in events:
        time.sleep(delay)
        r = httpx.post(payload["callback_url"], json=event, headers=headers, timeout=10)
        print(f"  callback {event['event']:9} -> {r.status_code} {r.text[:80]}", flush=True)


class Handler(BaseHTTPRequestHandler):
    delay = 1.0

    def do_POST(self):  # noqa: N802
        if self.path != "/webhook/competitive-analysis":
            return self._reply(404, {"message": "webhook not registered"})
        if not secrets_match(self.headers.get("X-Trigger-Secret", ""), settings.n8n_trigger_secret.get_secret_value()):
            return self._reply(403, {"message": "Authorization data is wrong!"})
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        execution_id = str(next(_executions))
        print(f"trigger job {payload['job_id']} -> execution {execution_id}", flush=True)
        threading.Thread(target=_call_back, args=(payload, execution_id, self.delay), daemon=True).start()
        self._reply(202, {"accepted": True, "execution_id": execution_id})

    def _reply(self, code: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5679)
    ap.add_argument("--delay", type=float, default=1.0, help="seconds before each callback")
    args = ap.parse_args()
    Handler.delay = args.delay
    print(f"Fake n8n on http://127.0.0.1:{args.port}/webhook/competitive-analysis", flush=True)
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
