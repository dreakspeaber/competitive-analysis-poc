// Clean pages: HTML to plain text, capped per page. Pages that failed or had no text are kept as sources with ok: false.
const cfg = $('Config').first().json;
const search = $('Collect search').first().json;
const urls = $('URL list').all();
const pages = $input.all();
const MAX = cfg.settings.maxCharsPerPage;

function fail(code, message) {
  throw new Error(`[${code}] ${message}`);
}
function decodeEntities(s) {
  return s
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&#(\d{1,6});/g, (m, n) => {
      const code = Number(n);
      return code > 0 && code < 0x110000 ? String.fromCodePoint(code) : ' ';
    });
}
function htmlToText(html) {
  const title = (/<title[^>]*>([\s\S]*?)<\/title>/i.exec(html) || [])[1] || '';
  const desc = (/<meta[^>]+name=["']description["'][^>]*content=["']([^"']*)["']/i.exec(html) || [])[1] || '';
  const body = html
    .replace(/<(script|style|noscript|svg|iframe|template|head|nav|footer)\b[\s\S]*?<\/\1>/gi, ' ')
    .replace(/<!--[\s\S]*?-->/g, ' ')
    .replace(/<br\s*\/?>|<\/(p|div|li|h[1-6]|tr|section|article|td|th|ul|ol|table)>/gi, '\n')
    .replace(/<[^>]+>/g, ' ');
  const text = decodeEntities([title, desc, body].join('\n'))
    .replace(/[ \t\f\v\r]+/g, ' ')
    .replace(/ *\n[\n ]*/g, '\n')
    .trim();
  return text;
}

const now = new Date().toISOString();
const companies = search.companies.map((c) => ({ ...c, pages: [] }));
const sources = [];

pages.forEach((item, i) => {
  const ref = urls[i] && urls[i].json;
  if (!ref) return;
  const j = item.json || {};
  const status = typeof j.statusCode === 'number' ? j.statusCode : null;
  const headers = j.headers || {};
  const ctype = String(headers['content-type'] || headers['Content-Type'] || '');
  // With responseFormat "text" and fullResponse, n8n puts the page in the output property ("data"), not "body".
  const page = typeof j.data === 'string' ? j.data : typeof j.body === 'string' ? j.body : null;
  let ok = !j.error && status !== null && status >= 200 && status < 300 && page !== null;
  if (ok && ctype && !/html|text\/plain|xml/i.test(ctype)) ok = false;
  let text = '';
  if (ok) {
    text = htmlToText(page).slice(0, MAX);
    if (text.length < 200) ok = false;
  }
  const company = companies[ref.company_index];
  sources.push({ url: ref.url, kind: 'page', company: company.name, fetched_at: now, ok, status });
  if (ok) company.pages.push({ url: ref.url, text });
});

const okPages = sources.filter((s) => s.ok).length;
const snippets = companies.reduce((n, c) => n + c.snippets.length, 0);
if (okPages === 0 && snippets === 0) {
  fail('research_failed', 'no page could be fetched and search returned no snippets');
}

return [{ json: { companies, sources, pages_ok: okPages, pages_failed: sources.length - okPages } }];
