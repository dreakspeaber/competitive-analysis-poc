# n8n workflow

`competitive-analysis.workflow.json` is the one workflow every customer's job runs through
(Option B in the design doc: web search, page fetch, two Claude passes). It is generated from
the Code node sources in `code/` by `build_workflow.mjs`, so edit `code/*.js`, then:

```bash
node n8n/build_workflow.mjs     # rewrites competitive-analysis.workflow.json
node --test n8n/tests/*.test.mjs  # runs every Code node against sample data, outside n8n
```

## Run it locally

1. Put the secrets in `.env` (see `.env.example`): `N8N_TRIGGER_SECRET`, `N8N_CALLBACK_SECRET`,
   `SERPER_API_KEY`, `AWS_BEARER_TOKEN_BEDROCK` and `AWS_REGION`.
2. `docker compose --env-file .env -f n8n/docker-compose.yml up -d`, open http://localhost:5678 and create the owner account.
   If another n8n already uses port 5678, either set `N8N_PORT=5679` in `.env` and change `N8N_WEBHOOK_URL`
   to the same port, or skip this step and load the workflow into that n8n with `--container <name>` below.
3. `python -m scripts.n8n_setup` (add `--container <name>` for an n8n you already run) creates the four credentials, imports the workflow, publishes it
   and checks that the webhook rejects calls without `X-Trigger-Secret`. Run it again after any change.

The secrets live only in n8n credentials. The workflow JSON names credentials by ID and name and
holds no values (`tests/test_workflow_export.py` checks this).

| Credential | Type | Header |
|---|---|---|
| Trigger secret | Header Auth | `X-Trigger-Secret` |
| Callback secret | Header Auth | `X-N8N-Secret` |
| Serper | Header Auth | `X-API-KEY` |
| Bedrock API key | Header Auth | `Authorization: Bearer <key>` |

## What it does

| # | Node | Does | On failure |
|---|---|---|---|
| 1 | Webhook, Respond 202 | Header Auth, answers `202 {"accepted": true, "execution_id"}` at once | n8n answers 403 |
| 2 | Config | Validates the payload; holds region, model and limits | `invalid_request` |
| 3 | Callback: running | `{"event": "running"}` to the backend | stops after 3 tries |
| 4 | Build queries, Serper search | `<name> pricing`, `<name> reviews` (+ `features` if prioritised) | |
| 5 | Collect search, URL list | Website first, then the company's own pages, then others; 5 per company | `research_failed` if every search failed |
| 6 | Fetch pages, Clean pages | 15 s per page, 3 at a time; HTML to text, 8,000 characters each | `research_failed` if nothing usable |
| 7 | Pass 1 prompts, LLM pass 1, Check pass 1 | Claude extracts facts per company (3 in parallel); facts citing any URL outside the evidence are dropped | `llm_error`, `invalid_result` |
| 8 | Pass 2 prompt, LLM pass 2, Validate result | Claude writes the report; citations are checked again and unsupported values become `unavailable` | `llm_error`, `invalid_result` |
| 9 | Callback: completed | `{"event": "completed", "execution_id", "model", "result"}` | stops after 3 tries |
| - | Failure, Callback: failed | Any Code node's error output: `{"event": "failed", "error_code", "error_message"}` | |

Claude is called on Amazon Bedrock with structured outputs (`output_config.format`), so both
passes return JSON that matches a schema. Pass 1 runs at effort `low`, pass 2 at `medium`.
The route is set in the Config node: `runtime` (default, `bedrock-runtime` InvokeModel with
`global.anthropic.claude-opus-5-5`) or `mantle` (Claude in Amazon Bedrock, `anthropic.claude-opus-5-5`).

The workflow times out after 8 minutes, before the backend's 10-minute watchdog. A run that
dies without a callback (n8n down, timeout) is failed by the watchdog with `timeout`.

## Result shape

`result` in the completed event, stored in `jobs.result`:

```text
executive_summary   string
profiles[]          name, role, website, summary, facts[] {dimension, claim, source_url}
comparison[]        dimension, values {<company name>: {value, status: sourced|unavailable, source_urls[]}}
differentiators[]   company, point, source_urls[]
strengths_weaknesses[]  company, strengths[], weaknesses[]
opportunities[], threats[]  text, basis: evidence|interpretation, source_urls[]
recommendations[]   priority, action, rationale, basis
sources[]           url, kind: page|search_result, company, fetched_at, ok, status
limitations[]       string
meta                model, generated_at, started_at, priorities, dimensions, usage {input_tokens, output_tokens}
```
