# Implementation note

## Architecture

```text
Customer (UI / curl) ──bearer token──> FastAPI backend ──POST webhook (X-Trigger-Secret)──> n8n workflow
                                          │   ^                                              │
                                          │   └── POST /internal/n8n/jobs/{id}/events ───────┘
                                          │        (X-N8N-Secret + per-job X-Callback-Token)
                                          └── Gmail API, as the customer's own connected account
```

- **Backend** (FastAPI, `app/`): customers and login, Gmail connection, jobs, report rendering, sending, and a
  watchdog. It is the only part that knows who the customer is and holds their Gmail grant.
- **n8n** (`n8n/`): one workflow does the research and the LLM work for every job. It gets only the analysis
  request and returns a result; it never sees customer IDs, email addresses or Gmail credentials.
- **Database**: SQLite through SQLModel. One file, no server to run, enough for a single-process proof of concept,
  and it keeps setup to `pip install`. The models are plain SQLModel, so `DATABASE_URL` can point at PostgreSQL
  for anything with concurrent writers.

### Status tracking: callbacks, not polling

The backend triggers the webhook, n8n answers `202` with its execution id at once, then calls the backend back with
`running`, `completed` (with the result) or `failed` (with an error code). Callbacks were chosen because the backend
learns the outcome as soon as it exists, n8n's execution API (and an n8n API key) is not needed, and the result
travels with the event. The cost is that a lost callback would leave a job hanging, so a watchdog fails any job with
no terminal callback after `STALE_JOB_MINUTES` (10; the workflow itself times out at 8) as `timeout`.

States: `queued` (record created, webhook called) → `running` → `completed` or `failed`. Anything after a terminal
state is refused with 409, so a retried callback cannot change a finished job or send a second email.

## Research sources

For each company the workflow runs Serper (Google search API) queries for pricing, reviews, headquarters and, if
prioritised, features. It then fetches up to 5 pages per company: the company's website first, then its own pages
from the results, then third-party pages. Pages are fetched with a plain GET (no cookies, no login), 3 at a time with
a 1 s pause, 15 s timeout, and cut to 8,000 characters of text. Every fact keeps the URL it came from, and every
fetched or searched URL is listed in the report's `sources` with whether it could be read.

Limitations: search results decide what is found; pages that need JavaScript, block bots or sit behind a login are
skipped and listed as unreadable; `robots.txt` is not checked, so the page count is kept small and requests are
throttled; prices are converted at fixed reference rates, not live ones. Each report states its own gaps in
`limitations`.

## LLM approach

Claude on Amazon Bedrock, called from n8n with structured outputs, so every answer is JSON that matches a schema.

1. **Pass 1, per company (3 in parallel)**: extract facts from that company's evidence only, each tagged with a
   dimension and the exact source URL, plus the dimensions with no evidence. Facts citing a URL that was not in the
   evidence are dropped in code.
2. **Pass 2, once**: write the report from the checked facts: executive summary, market perspective, comparison table,
   profiles, differentiators, strengths and weaknesses, opportunities and threats, and 3–5 prioritised
   recommendations. Comparison cells are `sourced` (with URLs) or `unavailable` ("Not found in sources").
   Opportunities, threats and recommendations carry `basis: evidence | interpretation`, so sourced facts and the
   model's judgement are kept apart.
3. **Validation in code** (`validate_result.js`): citations are checked again and any unsupported value becomes
   `unavailable`. The backend validates the shape once more before it stores the result.

## Workflow reuse

There is one workflow and one webhook for every customer. Everything customer-specific arrives in the webhook body
(company, competitors, priorities) plus the job's callback URL and token. No customer data, IDs or credentials are in
the workflow, so Customer A and Customer B run through the very same nodes.

## Customer data isolation

- The customer is decided only by the bearer token from `POST /auth/login`. Request bodies have no customer ID or
  sender field and reject unknown fields.
- Every job query is filtered by the token's customer. Another customer's job, result, report or send answers 404,
  the same as a job that does not exist (`tests/test_jobs.py::test_customers_only_see_their_own_jobs`).
- Callbacks are tied to one job: the URL carries the job ID and the per-job callback token is checked against that
  job's stored hash, so a callback cannot write a result into another job.

## Sender and recipient handling

- **Sender**: each customer connects their own Gmail with Google OAuth (authorization code + PKCE, scopes `openid`,
  `email` and `gmail.send` only). The one-time `state` ties the callback to the customer who started it, and the
  account's address comes from Google, not from the request. One Gmail account per customer.
- **Selection**: when a report is sent, the sender is looked up from the job's own customer. There is no input that
  could choose another customer's account.
- **Recipient**: given per job (`recipient_email`, required with `send_on_complete`) or per send. It must be a
  different address from the connected sender; the API answers 422 otherwise. Header injection is rejected by email
  validation.
- Every attempt is an `emails` row with sender, recipient, status and Gmail's message ID, which is the record that
  report A went from Gmail A to recipient A.

## Credential protection

- Gmail refresh tokens are encrypted with Fernet (`TOKEN_ENCRYPTION_KEY`) and never returned or logged. Access tokens
  live only in memory for one send. Disconnecting revokes the grant at Google and erases the stored token.
- Passwords are stored as salted scrypt; login tokens and per-job callback tokens are stored as SHA-256 hashes only.
  Callback tokens expire after 30 minutes and are cleared when the job finishes.
- The n8n secrets, Serper key and Bedrock key live in n8n credentials, loaded from `.env` by `scripts/n8n_setup.py`
  over stdin. The exported workflow JSON names credentials but holds no values (checked by a test).
- `.env` and `client_secret*.json` are git-ignored; settings are `SecretStr` so they do not print. Logs carry error
  codes and IDs, never tokens or message bodies.
- Known gap: the per-job callback token is part of the workflow input, so it appears in n8n's saved run data until it
  expires. Setting `EXECUTIONS_DATA_SAVE_ON_SUCCESS=none` in `n8n/docker-compose.yml` keeps it out.

## Error and status handling

- **Job errors** come back as `status: failed` with an `error_code` and `error_message`: `n8n_unreachable`,
  `n8n_auth`, `n8n_workflow_inactive`, `n8n_error` (trigger), `invalid_request`, `research_failed`, `llm_error`,
  `invalid_result` (workflow), and `timeout` (watchdog).
- **Email status is separate from job status**: a job can be `completed` while its email is `failed`. An email is
  `sent` only after Gmail answers 200 with a message ID. Gmail 429 and 5xx are retried with backoff; 401 or an
  `invalid_grant` refresh marks the connection `revoked` (`gmail_auth_revoked`); 403 and 400 fail without retry.
  An email left `pending` by a crash is failed by the watchdog.
- Example from the demo data: job `82755bce` failed with `n8n_unreachable` when n8n was down.

## Google OAuth testing limits

The consent screen is in Testing, so only addresses listed as test users can connect, and Google expires their
refresh tokens after 7 days. When that happens the next send fails with `gmail_auth_revoked`, the connection shows
`revoked`, and the customer reconnects from the UI. `gmail.send` is a sensitive scope, so a public app would need
Google's verification.
