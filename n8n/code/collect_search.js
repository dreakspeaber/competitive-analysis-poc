// Collect search: turns the Serper results into snippets and picks up to N pages per company to fetch.
const cfg = $('Config').first().json;
const queries = $('Build queries').all();
const results = $input.all();
const MAX_URLS = cfg.settings.maxUrlsPerCompany;
const SKIP_HOSTS = /(^|\.)(youtube\.com|youtu\.be|linkedin\.com|facebook\.com|instagram\.com|twitter\.com|x\.com|tiktok\.com|reddit\.com|quora\.com|pinterest\.com)$/;

function fail(code, message) {
  throw new Error(`[${code}] ${message}`);
}
function normUrl(u) {
  if (typeof u !== 'string') return null;
  const m = /^(https?):\/\/([^\/?#\s]+)([^#\s]*)/i.exec(u.trim());
  if (!m || !m[2].includes('.')) return null;
  return `${m[1].toLowerCase()}://${m[2].toLowerCase()}${m[3] || '/'}`;
}
function hostOf(u) {
  const m = /^https?:\/\/([^\/?#:]+)/i.exec(u || '');
  return m ? m[1].toLowerCase().replace(/^www\./, '') : '';
}
function urlKey(u) {
  return u.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/+(\?|$)/, '$1').toLowerCase();
}
function errorText(e) {
  if (!e) return 'unknown error';
  if (typeof e === 'string') return e.slice(0, 200);
  return String(e.message || e.description || e.httpCode || 'unknown error').slice(0, 200);
}

const companies = cfg.companies.map((c) => ({ ...c, snippets: [], urls: [] }));
let failed = 0;
let lastError = '';
const TOPIC_ORDER = ['pricing', 'features', 'headquarters', 'reviews'];

results.forEach((item, i) => {
  const src = queries[i] && queries[i].json;
  const j = item.json || {};
  if (!src || j.error || !Array.isArray(j.organic)) {
    failed += 1;
    lastError = errorText(j.error || 'no organic results field');
    return;
  }
  const co = companies[src.company_index];
  // Google's knowledge panel often states headquarters and founding facts; keep it as a search result.
  const kg = j.knowledgeGraph;
  const kgUrl = kg && normUrl(kg.descriptionLink || kg.website);
  if (kgUrl) {
    const attrs = Object.entries(kg.attributes || {}).map(([k, v]) => `${k}: ${v}`).join('; ');
    co.snippets.push({
      topic: src.topic,
      position: 0,
      title: String(kg.title || '').slice(0, 200),
      snippet: [kg.type, kg.description, attrs].filter(Boolean).join(' | ').slice(0, 800),
      url: kgUrl,
    });
  }
  j.organic.slice(0, cfg.settings.resultsPerQuery).forEach((r, pos) => {
    const url = normUrl(r && r.link);
    if (!url) return;
    co.snippets.push({
      topic: src.topic,
      position: typeof r.position === 'number' ? r.position : pos + 1,
      title: String(r.title || '').slice(0, 200),
      snippet: String(r.snippet || '').slice(0, 500),
      url,
    });
  });
});

if (results.length === 0 || failed === results.length) {
  fail('research_failed', `web search failed for every query (${lastError})`);
}

for (const c of companies) {
  const slug = c.name.toLowerCase().replace(/[^a-z0-9]/g, '');
  let own = c.website ? hostOf(c.website) : '';
  if (!own && slug.length >= 3) {
    const guess = c.snippets.find((s) => hostOf(s.url).replace(/[^a-z0-9]/g, '').includes(slug));
    own = guess ? hostOf(guess.url) : '';
  }
  c.own_host = own || null;
  const isOwn = (u) => own && (hostOf(u) === own || hostOf(u).endsWith('.' + own));

  const seen = new Set();
  const add = (u) => {
    if (!u || c.urls.length >= MAX_URLS) return;
    const host = hostOf(u);
    if (SKIP_HOSTS.test(host) || /\.pdf($|\?)/i.test(u)) return;
    const key = urlKey(u);
    if (seen.has(key)) return;
    seen.add(key);
    c.urls.push(u);
  };
  const ordered = [...c.snippets].sort(
    (a, b) => a.position - b.position || TOPIC_ORDER.indexOf(a.topic) - TOPIC_ORDER.indexOf(b.topic),
  );
  if (c.website) add(c.website);
  ordered.filter((s) => isOwn(s.url)).forEach((s) => add(s.url));
  ordered.filter((s) => !isOwn(s.url)).forEach((s) => add(s.url));
}

if (companies.every((c) => c.urls.length === 0)) {
  fail('research_failed', 'no web pages were found for any company');
}

return [{ json: { companies, search_failures: failed, search_queries: results.length } }];
