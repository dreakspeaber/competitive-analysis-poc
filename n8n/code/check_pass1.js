// Check pass 1: reads Claude's facts and drops any fact whose source_url is not a fetched page or search result for that company.
const cfg = $('Config').first().json;
const { companies } = $('Clean pages').first().json;
const prompts = $('Pass 1 prompts').all();
const FACT_DIMENSIONS = ['pricing', 'features', 'positioning', 'target_customers', 'go_to_market', 'reviews'];

function fail(code, message) {
  throw new Error(`[${code}] ${message}`);
}
function errorText(e) {
  if (!e) return 'unknown error';
  if (typeof e === 'string') return e.slice(0, 300);
  const status = e.httpCode || e.status || '';
  return `${status ? 'HTTP ' + status + ': ' : ''}${e.description || e.message || 'request failed'}`.slice(0, 300);
}
function readClaude(res, label) {
  if (!res || res.error) fail('llm_error', `${label}: ${errorText(res && res.error)}`);
  if (res.stop_reason === 'refusal') fail('llm_error', `${label}: the model declined the request`);
  if (res.stop_reason === 'max_tokens') fail('invalid_result', `${label}: the answer was cut off at max_tokens`);
  const text = (res.content || []).filter((b) => b && b.type === 'text').map((b) => b.text).join('').trim();
  if (!text) fail('invalid_result', `${label}: the answer had no text`);
  try {
    return JSON.parse(text.replace(/^```(?:json)?\s*|\s*```$/g, ''));
  } catch (e) {
    fail('invalid_result', `${label}: the answer was not valid JSON`);
  }
}
function urlKey(u) {
  return String(u || '').trim().replace(/^https?:\/\/(www\.)?/i, '').replace(/#.*$/, '').replace(/\/+(\?|$)/, '$1').toLowerCase();
}

const usage = { input_tokens: 0, output_tokens: 0 };
let dropped = 0;
const out = [];

$input.all().forEach((item, i) => {
  const ci = prompts[i] ? prompts[i].json.company_index : i;
  const c = companies[ci];
  const parsed = readClaude(item.json, `pass 1 for ${c.name}`);
  if (item.json.usage) {
    usage.input_tokens += item.json.usage.input_tokens || 0;
    usage.output_tokens += item.json.usage.output_tokens || 0;
  }
  const allowed = new Map();
  for (const p of c.pages) allowed.set(urlKey(p.url), p.url);
  for (const s of c.snippets) if (!allowed.has(urlKey(s.url))) allowed.set(urlKey(s.url), s.url);

  const perDim = {};
  const facts = [];
  for (const f of Array.isArray(parsed.facts) ? parsed.facts : []) {
    const url = f && allowed.get(urlKey(f.source_url));
    const ok = f && FACT_DIMENSIONS.includes(f.dimension) && typeof f.claim === 'string' && f.claim.trim() && url;
    if (!ok) {
      dropped += 1;
      continue;
    }
    perDim[f.dimension] = (perDim[f.dimension] || 0) + 1;
    if (perDim[f.dimension] > cfg.settings.maxFactsPerDimension) continue;
    facts.push({ dimension: f.dimension, claim: f.claim.trim().slice(0, 600), source_url: url });
  }
  const unavailable = FACT_DIMENSIONS.filter((d) => !perDim[d]);
  out.push({
    index: c.index,
    name: c.name,
    role: c.role,
    website: c.website,
    summary: typeof parsed.summary === 'string' ? parsed.summary.trim().slice(0, 1000) : '',
    facts,
    unavailable,
  });
});

if (out.length !== companies.length) fail('llm_error', `pass 1 returned ${out.length} of ${companies.length} answers`);
if (out.every((c) => c.facts.length === 0)) fail('invalid_result', 'pass 1 found no usable facts for any company');

out.sort((a, b) => a.index - b.index);
return [{ json: { companies: out, facts_dropped: dropped, usage, model: ($input.first().json || {}).model || cfg.llm.model } }];
