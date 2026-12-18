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

## Markets and currency

Pass 1 also returns each company's headquarters, the regions it sells in and its list prices exactly
as shown. `FX request` picks the report currency: the job's `currency`, else the one most of the
customer's own prices use, else USD. `FX rates` fetches that day's European Central Bank reference
rates from Frankfurter (no key), and `Convert prices` converts every price in code, so the model never
does the arithmetic. Pass 2 is told to quote prices in the report currency with the original in
brackets, and to write `market_perspective`. A currency without a rate keeps its original price and
is named in the limitations.

## Result shape

`result` in the completed event, stored in `jobs.result`:

```text
executive_summary   string
market_perspective  string: where each company is based and sells, and what that means for the comparison
markets[]           company, role, hq_country, regions[], market_scope: global|multi_region|national|unknown, source_urls[]
pricing             currency (report currency), basis: requested|customer_pricing|default,
                    fx {provider, date, rates_to_report_currency {<code>: rate}, error}, unconverted[],
                    points[] {company, plan, amount, currency, period, per_user, source_url, converted_amount, converted_monthly}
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
