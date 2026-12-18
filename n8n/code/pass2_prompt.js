// Pass 2 prompt: one Claude request that turns the checked facts into the report.
const cfg = $('Config').first().json;
const facts = $input.first().json;
const DIMS = cfg.dimensions;
const customer = facts.companies.find((c) => c.role === 'customer');
const CUR = facts.pricing.currency;
const SCOPE = { global: 'global', multi_region: 'several regions', national: 'one country', unknown: 'scope not stated' };

const urls = { type: 'array', items: { type: 'string' } };
const basis = { type: 'string', enum: ['evidence', 'interpretation'] };
const insight = {
  type: 'array',
  items: {
    type: 'object',
    additionalProperties: false,
    required: ['text', 'basis', 'source_urls'],
    properties: { text: { type: 'string' }, basis, source_urls: urls },
  },
};
const SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: [
    'executive_summary', 'market_perspective', 'profiles', 'comparison', 'differentiators', 'strengths_weaknesses',
    'opportunities', 'threats', 'recommendations', 'limitations',
  ],
  properties: {
    executive_summary: { type: 'string' },
    market_perspective: { type: 'string' },
    profiles: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['name', 'summary'],
        properties: { name: { type: 'string' }, summary: { type: 'string' } },
      },
    },
    comparison: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['dimension', 'values'],
        properties: {
          dimension: { type: 'string', enum: DIMS },
          values: {
            type: 'array',
            items: {
              type: 'object',
              additionalProperties: false,
              required: ['company', 'value', 'status', 'source_urls'],
              properties: {
                company: { type: 'string' },
                value: { type: 'string' },
                status: { type: 'string', enum: ['sourced', 'unavailable'] },
                source_urls: urls,
              },
            },
          },
        },
      },
    },
    differentiators: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['company', 'point', 'source_urls'],
        properties: { company: { type: 'string' }, point: { type: 'string' }, source_urls: urls },
      },
    },
    strengths_weaknesses: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['company', 'strengths', 'weaknesses'],
        properties: {
          company: { type: 'string' },
          strengths: { type: 'array', items: { type: 'string' } },
          weaknesses: { type: 'array', items: { type: 'string' } },
        },
      },
    },
    opportunities: insight,
    threats: insight,
    recommendations: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['priority', 'action', 'rationale', 'basis'],
        properties: { priority: { type: 'integer' }, action: { type: 'string' }, rationale: { type: 'string' }, basis },
      },
    },
    limitations: { type: 'array', items: { type: 'string' } },
  },
};

const SYSTEM = [
  `You write an evidence-backed competitive analysis for ${customer.name}, compared with two competitors.`,
  'You get checked facts about each company. Each fact has a source_url. Use only these facts; do not add outside knowledge.',
  `comparison: one row per dimension in this order: ${DIMS.join(', ')}. Each row has one value per company, using the exact company names given.`,
  'A value with status "sourced" must cite at least one source_url copied exactly from the facts. When the facts do not cover a company on a dimension, use status "unavailable", value "Not found in sources" and no source_urls.',
  'differentiators: what sets each company apart, each citing source_urls. strengths_weaknesses: one entry per company.',
  `opportunities, threats and recommendations are written for ${customer.name}. Mark each one basis "evidence" when facts directly support it, citing them, or "interpretation" when it is your judgement.`,
  cfg.priorities.length
    ? `The customer's priorities are ${cfg.priorities.join(', ')}. Weight the summary and recommendations toward them.`
    : 'The customer gave no priorities; weigh all dimensions evenly.',
  'recommendations: 3 to 5, priority 1 is the most important. limitations: name thin or missing evidence plainly.',
  'executive_summary: 4 to 6 sentences. Write plainly and specifically; no marketing language.',
  `Currency: the report currency is ${CUR}, the currency ${customer.name} is assessed in. Every price you write, in the comparison and anywhere else, is stated in ${CUR} using the converted figures given under "Prices", followed by the original price and currency in brackets, for example "${CUR} 1,234/user/month (USD 14)". Never convert a price yourself. A price marked "not converted" is given in its original currency and says so.`,
  'Compare like with like: say when prices differ in billing period (monthly or annual), per-user versus flat pricing, or come from a regional price list.',
  `market_perspective: 3 to 5 sentences on where each company is headquartered, which countries and regions it sells in, and how that geography shapes the comparison for ${customer.name}: who competes in the same markets, where regional pricing or local presence matters, and where one company is absent. Use only the market details and facts given; say plainly when a company's market is not stated.`,
].join('\n');

const lines = [];
const money = (n) => n.toLocaleString('en-US', { maximumFractionDigits: 2 });
for (const c of facts.companies) {
  lines.push(`## ${c.name} (${c.role === 'customer' ? 'customer' : 'competitor'})${c.website ? ' ' + c.website : ''}`);
  if (c.summary) lines.push(`Summary from pass 1: ${c.summary}`);
  const m = c.market || {};
  lines.push(
    m.source_urls && m.source_urls.length
      ? `Market: headquarters ${m.hq_country || 'not stated'}; sells in ${m.regions.length ? m.regions.join(', ') : 'regions not stated'}; scope ${SCOPE[m.market_scope] || 'not stated'} (source_url: ${m.source_urls.join(', ')})`
      : 'Market: not stated in the sources',
  );
  if ((c.price_points || []).length) {
    lines.push(`Prices (converted to ${CUR}):`);
    for (const p of c.price_points) {
      const unit = `${p.per_user ? '/user' : ''}${p.period === 'month' ? '/month' : p.period === 'year' ? '/year' : p.period === 'one_time' ? ' one-time' : ''}`;
      const conv = p.converted_amount === null ? 'not converted' : `${CUR} ${money(p.converted_amount)}${unit}`;
      lines.push(`- ${p.plan}: ${conv} (original ${p.currency} ${money(p.amount)}${unit}) (source_url: ${p.source_url})`);
    }
  }
  for (const f of c.facts) lines.push(`- [${f.dimension}] ${f.claim} (source_url: ${f.source_url})`);
  if (c.unavailable.length) lines.push(`No evidence found for: ${c.unavailable.join(', ')}`);
  lines.push('');
}

const fx = facts.pricing.fx;
const rateList = Object.entries(fx.rates_to_report_currency).map(([k, v]) => `1 ${k} = ${v} ${CUR}`);
lines.push(rateList.length ? `Exchange rates (${fx.provider}, ${fx.date}): ${rateList.join('; ')}` : `All prices are already in ${CUR}.`);
if (facts.pricing.unconverted.length) lines.push(`No exchange rate was available for: ${facts.pricing.unconverted.join(', ')}.`);

const body = {
  max_tokens: cfg.settings.pass2.maxTokens,
  system: SYSTEM,
  messages: [{ role: 'user', content: lines.join('\n') }],
  output_config: { effort: cfg.settings.pass2.effort, format: { type: 'json_schema', schema: SCHEMA } },
};
if (cfg.llm.provider === 'mantle') body.model = cfg.llm.model;
else body.anthropic_version = 'bedrock-2023-05-31';

return [{ json: { url: cfg.llm.url, headers: cfg.llm.headers, body } }];
