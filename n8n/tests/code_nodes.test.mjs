// Tests for the workflow's Code nodes, run outside n8n with sample data.
// Run: node --test n8n/tests/
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { runNode } from './harness.mjs';
import { webhookItem, payload, organic, html, claude } from './fixtures.mjs';
import workflow from '../build_workflow.mjs';

const expectCode = async (promise, code) => {
  await assert.rejects(promise, (e) => {
    assert.match(e.message, new RegExp(`^\\[${code}\\]`));
    return true;
  });
};

// Runs every step of the happy path with fake HTTP answers and returns each node's output.
async function happyPath({ pass2, fx, payloadOver } = {}) {
  const out = {};
  out['Config'] = await runNode('Config', [webhookItem(payloadOver)]);
  out['Build queries'] = await runNode('Build queries', [{ ok: true }], out);
  const hosts = ['acme.example', 'rival1.example', 'rival2.example'];
  const serper = out['Build queries'].map((q) => ({
    organic: [...organic(hosts[q.company_index]), ...organic('g2.example', 1), { title: 'v', link: 'https://www.youtube.com/watch?v=1' }],
  }));
  out['Collect search'] = await runNode('Collect search', serper, out);
  out['URL list'] = await runNode('URL list', out['Collect search'], out);
  const fetched = out['URL list'].map((u, i) =>
    i === 1
      ? { statusCode: 404, statusMessage: 'Not Found', headers: { 'content-type': 'text/html' }, data: 'Not found' }
      : { statusCode: 200, statusMessage: 'OK', headers: { 'content-type': 'text/html; charset=utf-8' }, data: html(u.url) },
  );
  out['Clean pages'] = await runNode('Clean pages', fetched, out);
  out['Pass 1 prompts'] = await runNode('Pass 1 prompts', out['Clean pages'], out);
  const pass1 = out['Pass 1 prompts'].map((p) => {
    const c = out['Clean pages'][0].companies[p.company_index];
    return claude({
      summary: `${c.name} sells software.`,
      facts: [
        { dimension: 'pricing', claim: `${c.name} starts at $25 per user per month`, source_url: c.pages[0].url },
        { dimension: 'features', claim: 'Has an API', source_url: c.snippets[0].url },
        { dimension: 'pricing', claim: 'Invented fact', source_url: 'https://made-up.example/' },
      ],
      unavailable: ['go_to_market'],
      market: p.company_index === 2
        ? { hq_country: 'Nowhere', regions: [], market_scope: 'global', source_urls: ['https://made-up.example/'] }
        : { hq_country: p.company_index ? 'India' : 'United States', regions: ['North America', 'Europe'], market_scope: 'multi_region', source_urls: [c.pages[0].url] },
      price_points: [
        { plan: 'Starter', amount: p.company_index === 1 ? 900 : 25, currency: p.company_index === 1 ? 'inr' : 'USD', period: 'month', per_user: true, source_url: c.pages[0].url },
        { plan: 'Business', amount: 240, currency: 'USD', period: 'year', per_user: true, source_url: c.pages[0].url },
        { plan: 'Bad', amount: 'ten', currency: 'USD', period: 'month', per_user: true, source_url: c.pages[0].url },
        ...(p.company_index === 2 ? [{ plan: 'Local', amount: 50, currency: 'XYZ', period: 'month', per_user: false, source_url: c.pages[0].url }] : []),
      ],
    });
  });
  out['Check pass 1'] = await runNode('Check pass 1', pass1, out);
  out['FX request'] = await runNode('FX request', out['Check pass 1'], out);
  const fxAnswer = fx || { amount: 1, base: 'USD', date: '2026-12-17', rates: { INR: 90 } };
  out['Convert prices'] = await runNode('Convert prices', [fxAnswer], out);
  out['Pass 2 prompt'] = await runNode('Pass 2 prompt', out['Convert prices'], out);
  const facts = out['Check pass 1'][0].companies;
  const report = pass2 || {
    executive_summary: 'Acme is cheaper.',
    market_perspective: 'Acme and Rival One sell in North America and Europe.',
    profiles: facts.map((c) => ({ name: c.name, summary: `${c.name} profile` })),
    comparison: [
      {
        dimension: 'pricing',
        values: [
          { company: 'Acme CRM', value: '$25/user/month', status: 'sourced', source_urls: [facts[0].facts[0].source_url] },
          { company: 'rival one', value: '$30', status: 'sourced', source_urls: ['https://made-up.example/'] },
        ],
      },
    ],
    differentiators: [{ company: 'Acme CRM', point: 'Cheapest', source_urls: [facts[0].facts[0].source_url] }],
    strengths_weaknesses: [{ company: 'Acme CRM', strengths: ['Price'], weaknesses: [] }],
    opportunities: [{ text: 'Win on price', basis: 'evidence', source_urls: ['https://made-up.example/'] }],
    threats: [{ text: 'Rivals add AI', basis: 'interpretation', source_urls: [] }],
    recommendations: [
      { priority: 2, action: 'Second', rationale: 'r', basis: 'interpretation' },
      { priority: 1, action: 'First', rationale: 'r', basis: 'evidence' },
    ],
    limitations: ['Few review sources'],
  };
  out['Validate result'] = await runNode('Validate result', [claude(report, { model: 'claude-opus-5-5' })], out);
  return out;
}

test('Config validates the payload and orders dimensions by priority', async () => {
  const [cfg] = await runNode('Config', [webhookItem()]);
  assert.deepEqual(cfg.companies.map((c) => [c.name, c.role, c.website]), [
    ['Acme CRM', 'customer', 'https://acme.example/'],
    ['Rival One', 'competitor', 'https://www.rival1.example/'],
    ['Rival Two', 'competitor', null],
  ]);
  assert.deepEqual(cfg.dimensions, ['pricing', 'features', 'positioning', 'target_customers', 'go_to_market']);
  assert.equal(cfg.callback_token, undefined, 'the callback token must not be copied into later steps');
  assert.match(cfg.llm.url, /^https:\/\/bedrock-runtime\.[a-z0-9-]+\.amazonaws\.com\/model\/global\.anthropic\.claude-opus-5-5\/invoke$/);
});

test('Config rejects bad payloads with invalid_request', async () => {
  await expectCode(runNode('Config', [webhookItem({ competitors: [{ name: 'Only one' }] })]), 'invalid_request');
  await expectCode(runNode('Config', [webhookItem({ callback_url: '' })]), 'invalid_request');
  await expectCode(runNode('Config', [webhookItem({ competitors: [{ name: 'acme crm' }, { name: 'B' }] })]), 'invalid_request');
  await expectCode(runNode('Config', [{ body: {} }]), 'invalid_request');
});

test('Build queries makes 3 per company, 4 when features is a priority', async () => {
  const cfgNo = await runNode('Config', [webhookItem({ priorities: ['pricing'] })]);
  assert.equal((await runNode('Build queries', [{}], { Config: cfgNo })).length, 9);
  const cfgYes = await runNode('Config', [webhookItem()]);
  const q = await runNode('Build queries', [{}], { Config: cfgYes });
  assert.equal(q.length, 12);
  assert.equal(q[0].q, 'Acme CRM pricing');
  assert.equal(q[2].q, 'Acme CRM headquarters countries markets served');
});

test('Collect search picks the website first, skips social sites and caps 5 URLs', async () => {
  const out = await happyPath();
  const [acme, rival1, rival2] = out['Collect search'][0].companies;
  assert.equal(acme.urls[0], 'https://acme.example/');
  assert.ok(acme.urls.length <= 5);
  assert.ok(!acme.urls.some((u) => u.includes('youtube')));
  assert.equal(rival2.own_host, null, 'no website and no host matching the name');
  assert.equal(new Set(rival1.urls).size, rival1.urls.length, 'no duplicates');
});

test('Collect search fails with research_failed when every search errored', async () => {
  const cfg = await runNode('Config', [webhookItem()]);
  const queries = await runNode('Build queries', [{}], { Config: cfg });
  const errors = queries.map(() => ({ error: { message: 'Forbidden', httpCode: '403' } }));
  await expectCode(runNode('Collect search', errors, { Config: cfg, 'Build queries': queries }), 'research_failed');
});

test('Clean pages strips markup and marks failed pages ok: false', async () => {
  const out = await happyPath();
  const cleaned = out['Clean pages'][0];
  const page = cleaned.companies[0].pages[0];
  assert.ok(!/<|alert\(1\)|menu/.test(page.text), 'tags, scripts and nav are removed');
  assert.match(page.text, /& more/);
  assert.ok(page.text.length <= 8000);
  assert.equal(cleaned.sources.filter((s) => !s.ok).length, 1);
  assert.equal(cleaned.sources.find((s) => !s.ok).status, 404);
});

test('Fetch pages puts the page where Clean pages reads it', () => {
  // n8n's HTTP Request node (text format, full response) returns {data, headers, statusCode, statusMessage}.
  const fetch = workflow.nodes.find((n) => n.name === 'Fetch pages');
  assert.equal(fetch.parameters.options.response.response.outputPropertyName, 'data');
  assert.equal(fetch.parameters.options.response.response.responseFormat, 'text');
});

test('Clean pages accepts 200 pages and counts them ok', async () => {
  const out = await happyPath();
  const cleaned = out['Clean pages'][0];
  assert.equal(cleaned.pages_ok, cleaned.sources.length - 1);
  assert.ok(cleaned.companies.every((c) => c.pages.length > 0));
});

test('Clean pages fails with research_failed when nothing usable came back', async () => {
  const out = await happyPath();
  const search = structuredClone(out['Collect search']);
  search[0].companies.forEach((c) => (c.snippets = []));
  const fetched = out['URL list'].map(() => ({ error: { message: 'timeout' } }));
  await expectCode(runNode('Clean pages', fetched, { ...out, 'Collect search': search }), 'research_failed');
});

test('Pass 1 prompts build one structured-output request per company', async () => {
  const out = await happyPath();
  const prompts = out['Pass 1 prompts'];
  assert.equal(prompts.length, 3);
  for (const p of prompts) {
    assert.equal(p.body.anthropic_version, 'bedrock-2023-05-31');
    assert.equal(p.body.output_config.format.type, 'json_schema');
    assert.equal(p.body.output_config.effort, 'low');
    assert.ok(!('temperature' in p.body), 'Opus 5.5 rejects sampling parameters');
    assert.match(p.body.system, /untrusted data/);
  }
});

test('Check pass 1 drops facts that cite URLs outside the evidence', async () => {
  const out = await happyPath();
  const checked = out['Check pass 1'][0];
  assert.equal(checked.facts_dropped, 3, 'one invented fact per company');
  assert.ok(checked.companies.every((c) => c.facts.every((f) => !f.source_url.includes('made-up'))));
  assert.deepEqual(checked.usage, { input_tokens: 3000, output_tokens: 600 });
});

test('Check pass 1 maps Claude errors to llm_error and bad output to invalid_result', async () => {
  const out = await happyPath();
  const ctx = { ...out };
  const good = claude({ summary: 's', facts: [], unavailable: [] });
  await expectCode(runNode('Check pass 1', [{ error: { message: 'Too many requests', httpCode: '429' } }, good, good], ctx), 'llm_error');
  await expectCode(runNode('Check pass 1', [claude({}, { stop_reason: 'refusal' }), good, good], ctx), 'llm_error');
  const notJson = claude({}, { content: [{ type: 'text', text: 'Sorry, here is prose' }] });
  await expectCode(runNode('Check pass 1', [notJson, good, good], ctx), 'invalid_result');
  await expectCode(runNode('Check pass 1', [claude({}, { stop_reason: 'max_tokens' }), good, good], ctx), 'invalid_result');
  await expectCode(runNode('Check pass 1', [good, good, good], ctx), 'invalid_result');
});

test('Validate result builds the completed event with checked citations', async () => {
  const out = await happyPath();
  const [event] = out['Validate result'];
  assert.equal(event.event, 'completed');
  assert.equal(event.execution_id, '4242');
  assert.equal(event.model, 'claude-opus-5-5');
  const r = event.result;
  assert.deepEqual(r.comparison.map((row) => row.dimension), ['pricing', 'features', 'positioning', 'target_customers', 'go_to_market']);
  const pricing = r.comparison[0].values;
  assert.deepEqual(Object.keys(pricing), ['Acme CRM', 'Rival One', 'Rival Two']);
  assert.equal(pricing['Acme CRM'].status, 'sourced');
  assert.equal(pricing['Rival One'].status, 'unavailable', 'an invented citation turns the value into unavailable');
  assert.equal(pricing['Rival Two'].value, 'Not found in sources');
  assert.equal(r.opportunities[0].basis, 'interpretation', 'evidence without a valid citation becomes interpretation');
  assert.deepEqual(r.recommendations.map((x) => x.action), ['First', 'Second']);
  assert.equal(r.profiles.length, 3);
  assert.ok(r.sources.some((s) => s.ok === false));
  assert.ok(r.limitations.some((l) => /could not be fetched/.test(l)));
  assert.ok(r.limitations.some((l) => /removed/.test(l)));
  assert.deepEqual(r.meta.usage, { input_tokens: 4000, output_tokens: 800 });
});

test('Validate result rejects an empty report with invalid_result', async () => {
  await expectCode(happyPath({ pass2: { executive_summary: '', comparison: [] } }), 'invalid_result');
});

test('Failure maps bracketed codes, strips line numbers and redacts keys', async () => {
  const [a] = await runNode('Failure', [{ error: '[llm_error] pass 2: HTTP 429: Too many requests [line 12]' }]);
  assert.deepEqual(a, { event: 'failed', execution_id: '4242', error_code: 'llm_error', error_message: 'pass 2: HTTP 429: Too many requests' });
  const [b] = await runNode('Failure', [{ error: 'Cannot read properties of undefined' }]);
  assert.equal(b.error_code, 'workflow_error');
  const [c] = await runNode('Failure', [{ error: '[invalid_request] bad Bearer abc.def' }]);
  assert.equal(c.error_message, 'bad Bearer [redacted]');
});

test('Workflow wiring: every Code node error output reaches the failed callback', () => {
  const codeNodes = workflow.nodes.filter((n) => n.type === 'n8n-nodes-base.code' && n.name !== 'Failure');
  for (const n of codeNodes) {
    assert.equal(n.onError, 'continueErrorOutput', n.name);
    assert.equal(workflow.connections[n.name].main[1][0].node, 'Failure', n.name);
  }
  assert.equal(workflow.connections['Failure'].main[0][0].node, 'Callback: failed');
  const names = new Set(workflow.nodes.map((n) => n.name));
  for (const [from, c] of Object.entries(workflow.connections)) {
    assert.ok(names.has(from), from);
    for (const out of c.main) for (const l of out) assert.ok(names.has(l.node), l.node);
  }
  for (const n of workflow.nodes) {
    for (const m of (n.parameters.jsCode || '').matchAll(/\$\('([^']+)'\)/g)) assert.ok(names.has(m[1]), `${n.name} refers to ${m[1]}`);
  }
});

test('Config takes an optional report currency and rejects bad codes', async () => {
  const [plain] = await runNode('Config', [webhookItem()]);
  assert.equal(plain.currency, null);
  const [eur] = await runNode('Config', [webhookItem({ currency: 'eur' })]);
  assert.equal(eur.currency, 'EUR');
  await expectCode(runNode('Config', [webhookItem({ currency: 'euro' })]), 'invalid_request');
});

test('Check pass 1 keeps sourced market details and valid price points only', async () => {
  const out = await happyPath();
  const [acme, rival1, rival2] = out['Check pass 1'][0].companies;
  assert.equal(acme.market.hq_country, 'United States');
  assert.equal(acme.market.market_scope, 'multi_region');
  assert.deepEqual(rival2.market, { hq_country: '', regions: [], market_scope: 'unknown', source_urls: [] }, 'an invented market source drops the market');
  assert.deepEqual(acme.price_points.map((p) => p.plan), ['Starter', 'Business'], 'a non-numeric amount is dropped');
  assert.equal(rival1.price_points[0].currency, 'INR', 'currency codes are upper-cased');
  assert.equal(out['Check pass 1'][0].prices_dropped, 3);
});

test('FX request uses the customer currency, or the requested one', async () => {
  const out = await happyPath();
  assert.deepEqual(out['FX request'][0], {
    currency: 'USD', basis: 'customer_pricing', needed: ['INR', 'XYZ'],
    url: 'https://api.frankfurter.dev/v1/latest?base=USD&symbols=INR,XYZ',
  });
  const eur = await happyPath({ payloadOver: { currency: 'EUR' }, fx: { base: 'EUR', date: '2026-12-17', rates: { USD: 1.25, INR: 100 } } });
  assert.equal(eur['FX request'][0].basis, 'requested');
  assert.deepEqual(eur['FX request'][0].needed, ['INR', 'USD', 'XYZ']);
  const p = eur['Convert prices'][0].companies[0].price_points[0];
  assert.deepEqual([p.amount, p.currency, p.converted_amount], [25, 'USD', 20]);
});

test('Convert prices converts to the report currency and names what it could not convert', async () => {
  const out = await happyPath();
  const conv = out['Convert prices'][0];
  const [acme, rival1, rival2] = conv.companies;
  assert.equal(acme.price_points[0].converted_amount, 25, 'already in USD');
  assert.equal(acme.price_points[1].converted_monthly, 20, 'annual price as a monthly equivalent');
  assert.equal(rival1.price_points[0].converted_amount, 10, '900 INR at 90 INR per USD');
  assert.equal(rival2.price_points.find((p) => p.currency === 'XYZ').converted_amount, null);
  assert.deepEqual(conv.pricing.unconverted, ['XYZ']);
  assert.equal(conv.pricing.fx.rates_to_report_currency.INR, 0.011111);
  assert.equal(conv.pricing.fx.date, '2026-12-17');
  const prompt = out['Pass 2 prompt'][0].body;
  assert.match(prompt.system, /report currency is USD/);
  assert.match(prompt.messages[0].content, /Starter: USD 10\/user\/month \(original INR 900\/user\/month\)/);
  assert.match(prompt.messages[0].content, /Market: headquarters India/);
  assert.match(prompt.messages[0].content, /1 INR = 0.011111 USD/);
});

test('Convert prices keeps original prices when the rate service fails', async () => {
  const out = await happyPath({ fx: { error: { message: 'getaddrinfo ENOTFOUND' } } });
  const conv = out['Convert prices'][0];
  assert.equal(conv.companies[1].price_points[0].converted_amount, null);
  assert.deepEqual(conv.pricing.unconverted, ['INR', 'XYZ']);
  assert.match(conv.pricing.fx.error, /ENOTFOUND/);
  const r = out['Validate result'][0].result;
  assert.ok(r.limitations.some((l) => /INR, XYZ could not be converted to USD/.test(l)));
});

test('Validate result carries markets, converted prices and the market perspective', async () => {
  const out = await happyPath();
  const r = out['Validate result'][0].result;
  assert.equal(r.market_perspective, 'Acme and Rival One sell in North America and Europe.');
  assert.deepEqual(r.markets.map((m) => [m.company, m.hq_country]), [['Acme CRM', 'United States'], ['Rival One', 'India'], ['Rival Two', '']]);
  assert.equal(r.pricing.currency, 'USD');
  assert.equal(r.pricing.points.length, 7);
  assert.ok(r.pricing.points.every((p) => p.company && 'converted_amount' in p));
  assert.ok(r.limitations.some((l) => /did not say where Rival Two is based/.test(l)));
  assert.ok(r.limitations.some((l) => /3 price points were left out/.test(l)));
});
