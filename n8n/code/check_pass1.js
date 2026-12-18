// Check pass 1: reads Claude's facts, market details and price points, and drops any that cite a URL that is not a fetched page or search result for that company.
const cfg = $('Config').first().json;
const { companies } = $('Clean pages').first().json;
const prompts = $('Pass 1 prompts').all();
const FACT_DIMENSIONS = ['pricing', 'features', 'positioning', 'target_customers', 'go_to_market', 'reviews', 'market'];
const SCOPES = ['global', 'multi_region', 'national', 'unknown'];
const PERIODS = ['month', 'year', 'one_time', 'unknown'];
const text = (v, max) => (typeof v === 'string' ? v.replace(/\s+/g, ' ').trim().slice(0, max) : '');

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
let pricesDropped = 0;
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

  // Market: kept only with at least one valid source.
  const m = parsed.market && typeof parsed.market === 'object' ? parsed.market : {};
  const marketSources = [...new Set((Array.isArray(m.source_urls) ? m.source_urls : []).map((u) => allowed.get(urlKey(u))).filter(Boolean))];
  const market = marketSources.length
    ? {
        hq_country: text(m.hq_country, 80),
        regions: [...new Set((Array.isArray(m.regions) ? m.regions : []).map((r) => text(r, 80)).filter(Boolean))].slice(0, 20),
        market_scope: SCOPES.includes(m.market_scope) ? m.market_scope : 'unknown',
        source_urls: marketSources,
      }
    : { hq_country: '', regions: [], market_scope: 'unknown', source_urls: [] };

  // Price points: a number, an ISO currency code and a valid source, or the price is dropped.
  const price_points = [];
  for (const p of Array.isArray(parsed.price_points) ? parsed.price_points : []) {
    const url = p && allowed.get(urlKey(p.source_url));
    const currency = p && typeof p.currency === 'string' ? p.currency.trim().toUpperCase() : '';
    const ok = url && /^[A-Z]{3}$/.test(currency) && typeof p.amount === 'number' && Number.isFinite(p.amount) && p.amount >= 0 && text(p.plan, 80);
    if (!ok || price_points.length >= cfg.settings.maxPricePointsPerCompany) {
      pricesDropped += 1;
      continue;
    }
    price_points.push({
      plan: text(p.plan, 80),
      amount: p.amount,
      currency,
      period: PERIODS.includes(p.period) ? p.period : 'unknown',
      per_user: p.per_user === true,
      source_url: url,
    });
  }
  out.push({
    index: c.index,
    name: c.name,
    role: c.role,
    website: c.website,
    summary: typeof parsed.summary === 'string' ? parsed.summary.trim().slice(0, 1000) : '',
    facts,
    unavailable,
    market,
    price_points,
  });
});

if (out.length !== companies.length) fail('llm_error', `pass 1 returned ${out.length} of ${companies.length} answers`);
if (out.every((c) => c.facts.length === 0)) fail('invalid_result', 'pass 1 found no usable facts for any company');

out.sort((a, b) => a.index - b.index);
return [{ json: { companies: out, facts_dropped: dropped, prices_dropped: pricesDropped, usage, model: ($input.first().json || {}).model || cfg.llm.model } }];
