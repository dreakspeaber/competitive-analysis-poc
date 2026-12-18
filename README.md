# Competitive Analysis POC

FastAPI backend that triggers one reusable n8n workflow per analysis job and emails the
report from each customer's own connected Gmail account.

```text
Browser (web UI)  ──>  FastAPI backend  ──trigger──>  n8n workflow  ──>  Serper (web search)
                         │   ^                            │          ──>  Amazon Bedrock (Claude)
                         │   └──────── callbacks ─────────┘
                         └──>  Gmail API (sends the report from the customer's connected account)
```

No key values are committed. Every secret is read from `.env` (git-ignored); `.env.example` lists every key.

How it works and why (architecture, research, LLM approach, isolation, credentials, errors): [IMPLEMENTATION.md](IMPLEMENTATION.md).

## Quick start

Requires Python 3.10 or newer, Node 20+ (only for the n8n Code node tests) and Docker (for n8n).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # then fill in the values: see "Configuration" below
python -m scripts.load_demo_data --password '<choose one>'   # Customer A with its demo jobs and results
fastapi dev app/main.py              # web UI at http://localhost:8000/, API docs at /docs
```

To add Customer B as well with a random password, run `python -m scripts.seed_customers` (it prints the password once).

## Test logins

No password is stored in this repo.

| What | Value | Used for |
|---|---|---|
| App login: name | `Customer A` | Sign in to the web UI or `POST /auth/login` |
| App login: password | the one you pass to `load_demo_data` | `--password` or `DEMO_CUSTOMER_PASSWORD`; only its scrypt hash is stored |
| Gmail test user | `test001abhi@gmail.com` | A test user on our Google Cloud project's OAuth consent screen; its password is shared separately |

The Gmail test user only works with our Google Cloud project's OAuth client, whose `GOOGLE_CLIENT_ID` and
`GOOGLE_CLIENT_SECRET` are also shared separately. With your own Google Cloud project,
follow "Gmail sending (Google Cloud)" below and add your own sending address as a test user instead.
Google may ask for a verification step when the test account signs in from a new device.

## Configuration

All settings come from environment variables or `.env` in the project root (`app/config.py`).
Values marked **secret** must never be committed.

### 1. Backend core

| Key | Required | Example / how to get it |
|---|---|---|
| `DATABASE_URL` | no | `sqlite:///./app.db` (default) |
| `TOKEN_ENCRYPTION_KEY` | yes, **secret** | Fernet key that encrypts stored Gmail refresh tokens: `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Changing it makes connected Gmail accounts unreadable: reconnect them. |
| `AUTH_TOKEN_TTL_MINUTES` | no | `1440` (24 h): how long a login's bearer token lasts |
| `DEMO_CUSTOMER_PASSWORD` | for `load_demo_data` | Password `scripts/load_demo_data.py` sets for Customer A, if `--password` is not given. **Secret** |

### 2. Gmail sending (Google Cloud)

| Key | Required | Example / how to get it |
|---|---|---|
| `GOOGLE_CLIENT_ID` | yes | `1234567890-abc.apps.googleusercontent.com` from the OAuth client |
| `GOOGLE_CLIENT_SECRET` | yes, **secret** | `GOCSPX-...` from the same OAuth client |
| `GOOGLE_REDIRECT_URI` | yes | `http://localhost:8000/oauth/google/callback` (default); must match the client exactly |
| `OAUTH_STATE_TTL_MINUTES` | no | `10`: how long a "Connect Gmail" link stays valid |

To use your own Google Cloud project:

1. In the [Google Cloud console](https://console.cloud.google.com/), create or pick a project.
2. **APIs & Services > Library**: enable the **Gmail API**.
3. **Google Auth platform > Branding / Audience** (the OAuth consent screen): user type **External**, publishing
   status **Testing**, and under **Test users** add every Gmail address that will send reports.
4. **Google Auth platform > Data access**: add the scopes `openid`, `.../auth/userinfo.email` and
   `https://www.googleapis.com/auth/gmail.send`. The app asks for nothing else.
5. **Google Auth platform > Clients > Create client**: type **Web application**, authorized redirect URI
   `http://localhost:8000/oauth/google/callback` (or your own `GOOGLE_REDIRECT_URI`).
6. Copy the client ID and secret into `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Do not commit the
   downloaded `client_secret*.json` (it is git-ignored).

While the consent screen is in Testing, refresh tokens expire after 7 days: reconnect Gmail in the UI when sending
reports `revoked`.

### 3. n8n (workflow runner)

| Key | Required | Example / how to get it |
|---|---|---|
| `N8N_HOST` | yes | `localhost`: where n8n answers, as this machine reaches it |
| `N8N_PORT` | yes | `5678` |
| `N8N_CONTAINER` | no | Name of an n8n container you already run (`docker ps`); empty uses `n8n/docker-compose.yml` |
| `N8N_WEBHOOK_URL` | no | Overrides `http://N8N_HOST:N8N_PORT/webhook/competitive-analysis` |
| `N8N_TRIGGER_SECRET` | yes, **secret** | Any long random string: `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`. Sent as `X-Trigger-Secret` to the webhook. |
| `N8N_CALLBACK_SECRET` | yes, **secret** | Another random string. n8n sends it as `X-N8N-Secret` on callbacks. |
| `CALLBACK_BASE_URL` | yes | How n8n reaches the backend: `http://host.docker.internal:8000` when n8n runs in Docker |
| `CALLBACK_TOKEN_TTL_MINUTES` | no | `30` |
| `STALE_JOB_MINUTES` | no | `10`: the watchdog fails jobs with no result after this long |
| `WATCHDOG_INTERVAL_SECONDS` | no | `60`; `0` turns the watchdog off |

Both secrets are loaded into n8n as credentials by `python -m scripts.n8n_setup`; run it again whenever they change.

### 4. Web search (Serper)

| Key | Required | Example / how to get it |
|---|---|---|
| `SERPER_API_KEY` | yes, **secret** | API key from [serper.dev](https://serper.dev) (dashboard > API key). Loaded into n8n by `scripts/n8n_setup.py`; the backend never calls Serper. |

### 5. LLM (Claude on Amazon Bedrock)

| Key | Required | Example / how to get it |
|---|---|---|
| `AWS_REGION` | yes | `us-east-1` |
| `BEDROCK_MODEL_ID` | yes | `global.anthropic.claude-opus-5-5`; list yours with `aws bedrock list-inference-profiles --region <region>` |
| `BEDROCK_AUTH` | yes | `api_key` or `iam` |
| `AWS_BEARER_TOKEN_BEDROCK` | if `BEDROCK_AUTH=api_key`, **secret** | Bedrock API key (AWS console > Bedrock > API keys) |
| `AWS_PROFILE` | if `BEDROCK_AUTH=iam` | AWS CLI profile in `~/.aws` whose keys may call `bedrock:InvokeModel` |

Check it end to end with `python -m scripts.n8n_setup --check-bedrock`.

### Minimal `.env`

```dotenv
TOKEN_ENCRYPTION_KEY=<fernet key>
GOOGLE_CLIENT_ID=<your client id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<your client secret>
GOOGLE_REDIRECT_URI=http://localhost:8000/oauth/google/callback
N8N_HOST=localhost
N8N_PORT=5678
N8N_TRIGGER_SECRET=<random>
N8N_CALLBACK_SECRET=<random>
CALLBACK_BASE_URL=http://host.docker.internal:8000
SERPER_API_KEY=<serper key>
AWS_REGION=us-east-1
BEDROCK_AUTH=api_key
AWS_BEARER_TOKEN_BEDROCK=<bedrock api key>
BEDROCK_MODEL_ID=global.anthropic.claude-opus-5-5
```

Then start n8n and load the workflow:

```bash
docker compose --env-file .env -f n8n/docker-compose.yml up -d   # create the n8n owner account at http://localhost:5678
python -m scripts.n8n_setup                                       # credentials, import, publish, webhook check
```

The n8n workflow is described in [n8n/README.md](n8n/README.md).

### Without Serper, Bedrock or n8n

`scripts/fake_n8n.py` follows the workflow's contract and returns a sample report, so every flow can be demoed locally:

```bash
python -m scripts.fake_n8n --port 5679
N8N_WEBHOOK_URL=http://127.0.0.1:5679/webhook/competitive-analysis CALLBACK_BASE_URL=http://127.0.0.1:8000 fastapi dev app/main.py
```

A company name containing "fail" makes it send a `failed` event instead.

## Demo data: Customer A

`demo/customer_a/` holds Customer A's jobs, run against the real n8n workflow, Serper and Bedrock:

| Job | Status | Company vs competitors |
|---|---|---|
| `82755bce` | failed (`n8n_unreachable`) | Pipedrive vs HubSpot CRM, Zoho CRM |
| `11e44fa3`, `6eea3b92`, `fccdfb85`, `c4b978d4`, `cc78ce47` | completed | Pipedrive vs HubSpot CRM, Zoho CRM |
| `a468bcfd` | completed, emailed from `test001abhi@gmail.com` | Notion vs Coda, Confluence |

- `jobs.json`: each job's request, status, errors and timings, and the email log
- `results/<job id>.json`: the raw result n8n returned
- `reports/<job id>.html` and `.txt`: the report exactly as it is emailed

`python -m scripts.load_demo_data` loads them into the database (skipping jobs already there) and sets Customer A's
password, so they show up in the web UI and `GET /jobs`. No passwords, token hashes or Gmail refresh tokens are exported:
connect Gmail again after loading. `python -m scripts.export_demo_data "Customer A"` refreshes the export.

## Tests

```bash
pytest                               # backend
node --test n8n/tests/*.test.mjs     # n8n Code nodes, outside n8n
```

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
| `POST /jobs` | Starts an analysis: `company`, two `competitors`, optional `priorities`, `recipient_email` (required with `send_on_complete`), `send_on_complete` |
| `GET /jobs`, `GET /jobs/{id}` | Status (`queued`, `running`, `completed`, `failed`), errors and email attempts |
| `GET /jobs/{id}/result` | The raw result JSON |
| `GET /jobs/{id}/report?format=html\|text` | The report exactly as it is emailed |
| `POST /jobs/{id}/send` | Emails the report from the connected Gmail to `recipient_email`, or to the job's recipient |
| `POST /internal/n8n/jobs/{id}/events` | n8n's `running`, `completed` and `failed` callbacks (`X-N8N-Secret` + the job's `X-Callback-Token`) |

Code layout: `app/static/` holds the web UI (plain HTML, CSS and JS), `app/routers/` holds the HTTP layer, and `app/services/` holds the integrations: `google_oauth.py`, `gmail.py`,
`n8n.py`, `reports.py`, `mailer.py`, `jobs.py` and `watchdog.py`. `app/templates/` holds the report templates.

## User flow

In the web UI: sign in as Customer A, click **Connect Gmail** and sign in on Google as the test user, start an analysis,
watch its status update live, read the report, and email it to as many recipients as you add. The recipient must
be a different address from the connected Gmail sender; the API answers 422 otherwise. The same with curl:

```bash
TOKEN=$(curl -s -X POST localhost:8000/auth/login -H 'Content-Type: application/json' \
  -d '{"name": "Customer A", "password": "<your password>"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
H="Authorization: Bearer $TOKEN"
# 1. Connect Gmail: open the returned URL in a browser and sign in as the test user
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
