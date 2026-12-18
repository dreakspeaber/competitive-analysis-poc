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
  maxPricePointsPerCompany: 20,
  // Exchange rates: Frankfurter serves the European Central Bank's daily reference rates, no key needed.
  fxUrl: 'https://api.frankfurter.dev/v1/latest',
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

// Report currency: the request's, else (decided after pass 1) the currency the customer's own prices are in.
let currency = null;
if (body.currency !== undefined && body.currency !== null && body.currency !== '') {
  if (typeof body.currency !== 'string' || !/^[A-Za-z]{3}$/.test(body.currency)) {
    fail('invalid_request', 'currency must be a 3-letter ISO 4217 code such as USD');
  }
  currency = body.currency.toUpperCase();
}

const priorities = [...new Set((Array.isArray(body.priorities) ? body.priorities : []).filter((p) => DIMENSIONS.includes(p)))];
// Priorities first, then the remaining dimensions, so the report always covers all five.
const dimensions = [...priorities, ...DIMENSIONS.filter((d) => !priorities.includes(d))];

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
    currency,
    settings: s,
    llm,
    started_at: new Date().toISOString(),
  },
}];
