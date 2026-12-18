# n8n workflow

`competitive-analysis.workflow.json` is the one workflow every customer's job runs through
(Option B in the design doc: web search, page fetch, two Claude passes). It is generated from
the Code node sources in `code/` by `build_workflow.mjs`, so edit `code/*.js`, then:

```bash
node n8n/build_workflow.mjs     # rewrites competitive-analysis.workflow.json
node --test n8n/tests/*.test.mjs  # runs every Code node against sample data, outside n8n
```

## Run it locally

1. Put the settings in `.env` (see `.env.example`): `N8N_TRIGGER_SECRET`, `N8N_CALLBACK_SECRET`,
   `SERPER_API_KEY`, `AWS_REGION`, `BEDROCK_MODEL_ID`, and either `AWS_BEARER_TOKEN_BEDROCK`
   (`BEDROCK_AUTH=api_key`) or an AWS CLI profile (`BEDROCK_AUTH=iam`, `AWS_PROFILE`).
2. Pick the n8n: `N8N_HOST` and `N8N_PORT` say where it answers. Set `N8N_CONTAINER` to the name of an
   n8n container you already run, or leave it empty and start the bundled one with
   `docker compose --env-file .env -f n8n/docker-compose.yml up -d` (then create the owner account in the UI).
3. `python -m scripts.n8n_setup` loads the credentials over stdin, imports the workflow (with your region,
   model and Bedrock auth), publishes it, restarts n8n and checks that the webhook rejects calls without
   `X-Trigger-Secret`. Run it again after any change. n8n will not publish while a credential is missing,
   so a key not yet in `.env` is loaded as a placeholder and the run fails at that step with a clear error.
4. `python -m scripts.n8n_setup --check-bedrock` makes one Claude call through the workflow's own LLM node
   (it adds a small "Competitive analysis: Bedrock check" workflow to n8n).

To see which Claude models your AWS account can call: `aws bedrock list-inference-profiles --region <region>`,
then try one with `aws bedrock-runtime invoke-model`. Listed is not the same as enabled.

The secrets live only in n8n credentials. The workflow JSON names credentials by ID and name and
holds no values (`tests/test_workflow_export.py` checks this).

| Credential | Type | Used for |
|---|---|---|
| Trigger secret | Header Auth | `X-Trigger-Secret` on the webhook |
| Callback secret | Header Auth | `X-N8N-Secret` on the callbacks |
| Serper | Header Auth | `X-API-KEY` |
| Bedrock API key | Header Auth | `Authorization: Bearer <key>` (`BEDROCK_AUTH=api_key`) |
| AWS IAM (Bedrock) | AWS (IAM) | SigV4 signing with the profile's keys (`BEDROCK_AUTH=iam`) |

## What it does

| # | Node | Does | On failure |
|---|---|---|---|
| 1 | Webhook, Respond 202 | Header Auth, answers `202 {"accepted": true, "execution_id"}` at once | n8n answers 403 |
| 2 | Config | Validates the payload; holds region, model and limits | `invalid_request` |
| 3 | Callback: running | `{"event": "running"}` to the backend | stops after 3 tries |
| 4 | Build queries, Serper search | `<name> pricing`, `<name> reviews`, `<name> headquarters` (+ `features` if prioritised) | |
| 5 | Collect search, URL list | Website first, then the company's own pages, then others; 5 per company | `research_failed` if every search failed |
| 6 | Fetch pages, Clean pages | 15 s per page, 3 at a time; HTML to text, 8,000 characters each | `research_failed` if nothing usable |
| 7 | Pass 1 prompts, LLM pass 1, Check pass 1 | Claude extracts facts, the home country, regions and market scope, and every list price as shown, per company (3 in parallel); facts citing any URL outside the evidence are dropped | `llm_error`, `invalid_result` |
| 7b | Convert prices | Puts every price into the customer's currency at the fixed reference rates in Config (no rate service is called) | |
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
market_perspective  string: how home countries, regions and market scope affect the comparison
profiles[]          name, role, website, summary, market {headquarters_country, regions[], scope, source_urls[]},
                    facts[] {dimension, claim, source_url}
pricing             base_currency, base_currency_reason, rates {as_of, per_one_unit_in_base {CUR: rate}, note},
                    plans[] {company, plan, amount, currency, period, unit, amount_in_base, monthly_in_base, source_url},
                    unconverted_currencies[]
comparison[]        dimension (market first), values {<company name>: {value, status: sourced|unavailable, source_urls[]}}
differentiators[]   company, point, source_urls[]
strengths_weaknesses[]  company, strengths[], weaknesses[]
opportunities[], threats[]  text, basis: evidence|interpretation, source_urls[]
recommendations[]   priority, action, rationale, basis
sources[]           url, kind: page|search_result, company, fetched_at, ok, status
limitations[]       string
meta                model, generated_at, started_at, priorities, dimensions, base_currency, usage {input_tokens, output_tokens}
```

## Currency

Prices are compared in the customer's currency: the one its own prices are listed in, else its home
country's, else USD. Other currencies are converted in the Convert prices node at the fixed reference
rates in the Config node (`settings.fx`, approximate 2025 averages). No rate service is called, and
the report prints the rates it used next to the pricing table.
