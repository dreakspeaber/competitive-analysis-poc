// Config: validates the trigger payload and holds the workflow's settings.
// No secrets live here: API keys are n8n credentials on the HTTP Request nodes.
const SETTINGS = {
  // LLM route. "runtime" = bedrock-runtime InvokeModel, "mantle" = Claude in Amazon Bedrock (Messages API).
  llmProvider: 'runtime',
  awsRegion: 'us-east-1',
  runtimeModelId: 'global.anthropic.claude-opus-5-5',
  mantleModelId: 'anthropic.claude-opus-5-5',
  pass1: { maxTokens: 16000, effort: 'low', timeoutMs: 120000 },
  pass2: { maxTokens: 32000, effort: 'medium', timeoutMs: 180000 },
  resultsPerQuery: 10,
  maxUrlsPerCompany: 5,
  maxCharsPerPage: 8000,
  maxFactsPerDimension: 8,
  // Fixed reference exchange rates, units of each currency per 1 USD. No rate service is called:
  // these are approximate 2025 averages, and the report prints them next to every converted price.
  fx: {
    asOf: '2025 average (approximate)',
    perUsd: {
      USD: 1, EUR: 0.89, GBP: 0.76, INR: 86.5, JPY: 150, CNY: 7.2, AUD: 1.55, CAD: 1.4, NZD: 1.71,
      SGD: 1.32, HKD: 7.8, CHF: 0.83, SEK: 9.9, NOK: 10.3, DKK: 6.6, PLN: 3.77, CZK: 22.3, ILS: 3.5,
      AED: 3.67, SAR: 3.75, BRL: 5.6, MXN: 18.9, ZAR: 18.0, KRW: 1400, IDR: 16400, PHP: 57.5,
      MYR: 4.35, THB: 33.0, TRY: 39.0,
    },
  },
};
const DIMENSIONS = ['pricing', 'features', 'positioning', 'target_customers', 'go_to_market'];

function fail(code, message) {
  throw new Error(`[${code}] ${message}`);
}
function normUrl(u) {
  if (typeof u !== 'string') return null;
  let s = u.trim();
  if (!s) return null;
  if (!/^https?:\/\//i.test(s)) s = 'https://' + s;
  const m = /^(https?):\/\/([^\/?#\s]+)([^#\s]*)/i.exec(s);
  if (!m || !m[2].includes('.')) return null;
  return `${m[1].toLowerCase()}://${m[2].toLowerCase()}${m[3] || '/'}`;
}
function cleanName(v) {
  return typeof v === 'string' ? v.replace(/\s+/g, ' ').trim().slice(0, 100) : '';
}

const body = ($input.first().json || {}).body || {};
if (typeof body.job_id !== 'string' || !body.job_id) fail('invalid_request', 'job_id is missing');
if (typeof body.callback_url !== 'string' || !/^https?:\/\//.test(body.callback_url)) fail('invalid_request', 'callback_url is missing');
if (typeof body.callback_token !== 'string' || !body.callback_token) fail('invalid_request', 'callback_token is missing');
if (!body.company || !cleanName(body.company.name)) fail('invalid_request', 'company.name is required');
if (!Array.isArray(body.competitors) || body.competitors.length !== 2 || body.competitors.some((c) => !c || !cleanName(c.name))) {
  fail('invalid_request', 'exactly 2 competitors, each with a name, are required');
}

const companies = [
  { ...body.company, role: 'customer' },
  ...body.competitors.map((c) => ({ ...c, role: 'competitor' })),
].map((c, index) => ({ index, name: cleanName(c.name), website: normUrl(c.website), role: c.role }));
const names = companies.map((c) => c.name.toLowerCase());
if (new Set(names).size !== names.length) fail('invalid_request', 'company and competitor names must be different');

const priorities = [...new Set((Array.isArray(body.priorities) ? body.priorities : []).filter((p) => DIMENSIONS.includes(p)))];
// Priorities first, then the remaining dimensions, so the report always covers all five.
const dimensions = [...priorities, ...DIMENSIONS.filter((d) => !priorities.includes(d))];
// The comparison opens with each company's market (home country, regions, scope), so the rest reads in context.
const comparisonRows = ['market', ...dimensions];

const s = SETTINGS;
const llm = s.llmProvider === 'mantle'
  ? {
      provider: 'mantle',
      model: s.mantleModelId,
      url: `https://bedrock-mantle.${s.awsRegion}.api.aws/anthropic/v1/messages`,
      headers: { 'content-type': 'application/json', 'anthropic-version': '2026-10-21' },
    }
  : {
      provider: 'runtime',
      model: s.runtimeModelId,
      url: `https://bedrock-runtime.${s.awsRegion}.amazonaws.com/model/${encodeURIComponent(s.runtimeModelId)}/invoke`,
      // An explicit content-type: n8n's AWS (IAM) signer would otherwise send form encoding.
      headers: { accept: 'application/json', 'content-type': 'application/json' },
    };

return [{
  json: {
    job_id: body.job_id,
    companies,
    priorities,
    dimensions,
    comparison_rows: comparisonRows,
    settings: s,
    llm,
    started_at: new Date().toISOString(),
  },
}];
