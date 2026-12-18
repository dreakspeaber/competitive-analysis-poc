# Competitive Analysis POC

FastAPI backend that triggers one reusable n8n workflow per analysis job and emails the
report from each customer's own connected Gmail account.

## Setup

Requires Python 3.10 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in the values
python -m scripts.seed_customers   # prints Customer A and B passwords once
fastapi dev app/main.py     # http://localhost:8000/docs
```

Open http://localhost:8000/ for the web UI: create an account or sign in, connect Gmail, start an analysis,
watch its status update live, read the report, and email it to as many recipients as you add.
To try it without Serper or Bedrock, run `python -m scripts.fake_n8n --port 5679` and start the app with
`N8N_WEBHOOK_URL=http://localhost:5679/webhook/competitive-analysis CALLBACK_BASE_URL=http://localhost:8000`.

Run the tests with `pytest`, and the n8n Code node tests with `node --test n8n/tests/*.test.mjs`.

The n8n workflow, its Docker Compose file and its setup script are described in [n8n/README.md](n8n/README.md).

## API

Every call except signup, login, the OAuth callback and the n8n callback needs `Authorization: Bearer <token>`,
where the token comes from `POST /auth/login`. Tokens last 24 hours (`AUTH_TOKEN_TTL_MINUTES`) and end at once on logout;
only their SHA-256 hash is stored, and passwords are stored as salted scrypt. A customer only ever sees its own jobs.

| Method and path | Does |
|---|---|
| `POST /auth/signup` | Creates a customer: `name` (unique) and `password` (8+ characters) |
| `POST /auth/login` | `name`, `password` → `access_token`, `token_type`, `expires_at`, `expires_in_seconds` |
| `POST /auth/logout` | Ends this token; `?all=true` ends every token of the customer |
| `GET /me` | The signed-in customer, and the connected sender address |
| `POST /oauth/google/start` | Returns Google's consent URL (PKCE, `gmail.send` + email only, valid 10 minutes) |
| `GET /oauth/google/callback` | Google redirects the browser here; stores the encrypted refresh token |
| `GET /me/email-account` | The connected Gmail account and its status (`active`, `revoked`, `error`) |
| `DELETE /me/email-account` | Revokes the grant at Google and stops sending |
| `POST /jobs` | Starts an analysis: `company`, two `competitors`, optional `priorities`, `recipient_email`, `send_on_complete` |
| `GET /jobs`, `GET /jobs/{id}` | Status (`queued`, `running`, `completed`, `failed`), errors and email attempts |
| `GET /jobs/{id}/result` | The raw result JSON |
| `GET /jobs/{id}/report?format=html\|text` | The report exactly as it is emailed |
| `POST /jobs/{id}/send` | Emails the report from the connected Gmail; optional `recipient_email` |
| `POST /internal/n8n/jobs/{id}/events` | n8n's `running`, `completed` and `failed` callbacks (`X-N8N-Secret` + the job's `X-Callback-Token`) |

Code layout: `app/static/` holds the web UI (plain HTML, CSS and JS), `app/routers/` holds the HTTP layer, and `app/services/` holds the integrations: `google_oauth.py`, `gmail.py`,
`n8n.py`, `reports.py`, `mailer.py`, `jobs.py` and `watchdog.py`. `app/templates/` holds the report templates.

## User flow

```bash
TOKEN=$(curl -s -X POST localhost:8000/auth/login -H 'Content-Type: application/json' \
  -d '{"name": "Customer A", "password": "<printed by the seed script>"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
H="Authorization: Bearer $TOKEN"
# 1. Connect Gmail: open the returned URL in a browser signed in to the sending account
curl -s -X POST localhost:8000/oauth/google/start -H "$H"
curl -s localhost:8000/me -H "$H"                       # sender_email is now set
# 2. Start a job
curl -s -X POST localhost:8000/jobs -H "$H" -H 'Content-Type: application/json' -d '{
  "company": {"name": "Notion", "website": "notion.so"},
  "competitors": [{"name": "Coda"}, {"name": "Confluence"}],
  "priorities": ["pricing", "features"],
  "recipient_email": "you@example.com", "send_on_complete": true}'
# 3. Poll until completed; the email goes out by itself, or send it again with POST /jobs/{id}/send
curl -s localhost:8000/jobs/<id> -H "$H"
# 4. Log out: the token stops working at once
curl -s -X POST localhost:8000/auth/logout -H "$H"
```

Google Cloud setup: the OAuth client must list `GOOGLE_REDIRECT_URI` as an authorized redirect URI, the Gmail API
must be enabled, and while the consent screen is in Testing, each sending account must be added as a test user.

### Without the Serper and Bedrock keys

`scripts/fake_n8n.py` follows the workflow's contract and returns a sample report, so every flow can be demoed locally:

```bash
python -m scripts.fake_n8n --port 5679
N8N_WEBHOOK_URL=http://127.0.0.1:5679/webhook/competitive-analysis CALLBACK_BASE_URL=http://127.0.0.1:8000 fastapi dev app/main.py
```

A company name containing "fail" makes it send a `failed` event instead.

## Status

- [x] Step 1: settings, SQLite through SQLModel, tables, API-key auth, `GET /me`, `GET /health`
- [x] Step 2: Gmail OAuth connect (PKCE, one-time state, scope check, encrypted refresh token, disconnect with revoke)
- [x] Step 3: jobs, the n8n trigger and the authenticated callbacks
- [x] Step 4: report templates (email-safe HTML and plain text, escaped model output, http(s)-only links)
- [x] Step 5: Gmail sending (retries on 429/5xx, revoked grants detected) and the watchdog (stale jobs and stuck emails)
- [x] Step 6: n8n research and LLM workflow, published to the running n8n; Bedrock verified through n8n

Live status: Gmail sending verified. The live n8n run reaches the backend and calls back; it stops at web search
(`research_failed`) until `SERPER_API_KEY` is in `.env` and `python -m scripts.n8n_setup` is run again.
