// Validate result: checks Claude's report, keeps only citations that point at evidence, and builds the "completed" event.
const cfg = $('Config').first().json;
const cleaned = $('Clean pages').first().json;
const pass1 = $('Convert prices').first().json;
const res = $input.first().json;
const NOT_FOUND = 'Not found in sources';

function fail(code, message) {
  throw new Error(`[${code}] ${message}`);
}
function errorText(e) {
  if (!e) return 'unknown error';
  if (typeof e === 'string') return e.slice(0, 300);
  const status = e.httpCode || e.status || '';
  return `${status ? 'HTTP ' + status + ': ' : ''}${e.description || e.message || 'request failed'}`.slice(0, 300);
}
function readClaude(r, label) {
  if (!r || r.error) fail('llm_error', `${label}: ${errorText(r && r.error)}`);
  if (r.stop_reason === 'refusal') fail('llm_error', `${label}: the model declined the request`);
  if (r.stop_reason === 'max_tokens') fail('invalid_result', `${label}: the answer was cut off at max_tokens`);
  const text = (r.content || []).filter((b) => b && b.type === 'text').map((b) => b.text).join('').trim();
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
const str = (v, max = 2000) => (typeof v === 'string' ? v.trim().slice(0, max) : '');
const arr = (v) => (Array.isArray(v) ? v : []);

const report = readClaude(res, 'pass 2');
if (!str(report.executive_summary)) fail('invalid_result', 'pass 2: executive_summary is empty');
if (!arr(report.comparison).length) fail('invalid_result', 'pass 2: comparison is empty');

// Every URL the report may cite: pages we fetched and search results we saw.
const allowed = new Map();
for (const c of cleaned.companies) {
  for (const p of c.pages) allowed.set(urlKey(p.url), p.url);
  for (const s of c.snippets) if (!allowed.has(urlKey(s.url))) allowed.set(urlKey(s.url), s.url);
}
let citationsDropped = 0;
const cite = (list) => {
  const out = [];
  for (const u of arr(list)) {
    const hit = allowed.get(urlKey(u));
    if (hit && !out.includes(hit)) out.push(hit);
    else if (!hit) citationsDropped += 1;
  }
  return out;
};

const names = pass1.companies.map((c) => c.name);
const byLower = new Map(names.map((n) => [n.toLowerCase(), n]));
const nameOf = (v) => byLower.get(String(v || '').trim().toLowerCase()) || null;

// comparison: every dimension, every company, keyed by company name.
const rows = new Map(arr(report.comparison).map((r) => [r && r.dimension, r]));
const comparison = cfg.dimensions.map((dimension) => {
  const values = {};
  for (const name of names) values[name] = { value: NOT_FOUND, status: 'unavailable', source_urls: [] };
  const row = rows.get(dimension);
  for (const v of arr(row && row.values)) {
    const name = nameOf(v && v.company);
    if (!name) continue;
    const sources = cite(v.source_urls);
    const value = str(v.value, 600);
    values[name] = v.status === 'sourced' && sources.length && value
      ? { value, status: 'sourced', source_urls: sources }
      : { value: NOT_FOUND, status: 'unavailable', source_urls: [] };
  }
  return { dimension, values };
});

const insights = (list) =>
  arr(list)
    .map((x) => {
      const text = str(x && x.text, 800);
      const sources = cite(x && x.source_urls);
      const basis = x && x.basis === 'evidence' && sources.length ? 'evidence' : 'interpretation';
      return text ? { text, basis, source_urls: basis === 'evidence' ? sources : [] } : null;
    })
    .filter(Boolean);

const llmProfiles = new Map(arr(report.profiles).map((p) => [nameOf(p && p.name), p]));
const profiles = pass1.companies.map((c) => ({
  name: c.name,
  role: c.role,
  website: c.website,
  summary: str((llmProfiles.get(c.name) || {}).summary, 1500) || c.summary,
  facts: c.facts,
}));

// Where each company is based and sells, from pass 1 (already checked against the evidence).
const markets = pass1.companies.map((c) => ({ company: c.name, role: c.role, ...c.market }));
const missingMarket = markets.filter((m) => !m.source_urls.length).map((m) => m.company);

// Prices in the report currency, converted in code from the day's reference rates.
const pricing = {
  ...pass1.pricing,
  points: pass1.companies.flatMap((c) => c.price_points.map((p) => ({ company: c.name, ...p }))),
};

const differentiators = arr(report.differentiators)
  .map((d) => {
    const company = nameOf(d && d.company);
    const point = str(d && d.point, 800);
    const sources = cite(d && d.source_urls);
    return company && point && sources.length ? { company, point, source_urls: sources } : null;
  })
  .filter(Boolean);

const strengths_weaknesses = names.map((name) => {
  const e = arr(report.strengths_weaknesses).find((x) => nameOf(x && x.company) === name) || {};
  return {
    company: name,
    strengths: arr(e.strengths).map((s) => str(s, 400)).filter(Boolean),
    weaknesses: arr(e.weaknesses).map((s) => str(s, 400)).filter(Boolean),
  };
});

const recommendations = arr(report.recommendations)
  .map((r, i) => ({
    priority: Number.isInteger(r && r.priority) ? r.priority : i + 1,
    action: str(r && r.action, 600),
    rationale: str(r && r.rationale, 1200),
    basis: r && r.basis === 'evidence' ? 'evidence' : 'interpretation',
  }))
  .filter((r) => r.action)
  .sort((a, b) => a.priority - b.priority);

const limitations = arr(report.limitations).map((s) => str(s, 600)).filter(Boolean);
if (pricing.unconverted.length) {
  limitations.push(`Prices in ${pricing.unconverted.join(', ')} could not be converted to ${pricing.currency}${pricing.fx.error ? ' (' + pricing.fx.error + ')' : ''}; they are shown in their original currency.`);
}
if (missingMarket.length) limitations.push(`The sources did not say where ${missingMarket.join(' and ')} is based or which markets it serves.`);
if (pass1.prices_dropped) limitations.push(`${pass1.prices_dropped} price points were left out because they lacked a clear amount, currency or source.`);
if (cleaned.pages_failed) limitations.push(`${cleaned.pages_failed} of ${cleaned.sources.length} pages could not be fetched or had no readable text.`);
const dropped = pass1.facts_dropped + citationsDropped;
if (dropped) limitations.push(`${dropped} claims or citations were removed because they did not point at a fetched page or search result.`);

const cited = new Set();
for (const p of profiles) for (const f of p.facts) cited.add(f.source_url);
for (const row of comparison) for (const v of Object.values(row.values)) v.source_urls.forEach((u) => cited.add(u));
for (const m of markets) m.source_urls.forEach((u) => cited.add(u));
for (const p of pricing.points) cited.add(p.source_url);
const sources = [...cleaned.sources];
const listed = new Set(sources.map((s) => urlKey(s.url)));
for (const c of cleaned.companies) {
  for (const s of c.snippets) {
    if (cited.has(s.url) && !listed.has(urlKey(s.url))) {
      listed.add(urlKey(s.url));
      sources.push({ url: s.url, kind: 'search_result', company: c.name, fetched_at: cleaned.sources[0] ? cleaned.sources[0].fetched_at : new Date().toISOString(), ok: true, status: null });
    }
  }
}

const usage = {
  input_tokens: pass1.usage.input_tokens + ((res.usage && res.usage.input_tokens) || 0),
  output_tokens: pass1.usage.output_tokens + ((res.usage && res.usage.output_tokens) || 0),
};
const model = res.model || pass1.model || cfg.llm.model;

const result = {
  executive_summary: str(report.executive_summary, 4000),
  market_perspective: str(report.market_perspective, 3000),
  markets,
  pricing,
  profiles,
  comparison,
  differentiators,
  strengths_weaknesses,
  opportunities: insights(report.opportunities),
  threats: insights(report.threats),
  recommendations,
  sources,
  limitations,
  meta: {
    model,
    generated_at: new Date().toISOString(),
    started_at: cfg.started_at,
    priorities: cfg.priorities,
    dimensions: cfg.dimensions,
    usage,
  },
};

return [{ json: { event: 'completed', execution_id: String($execution.id), model, result } }];
