// FX request: picks the report currency and builds the exchange-rate request for every other currency in the price points.
// Report currency: the one the request named, else the one most of the customer's own prices are in, else USD.
const cfg = $('Config').first().json;
const pass1 = $input.first().json;
const customer = pass1.companies.find((c) => c.role === 'customer') || pass1.companies[0];

const counts = new Map();
for (const p of customer.price_points || []) counts.set(p.currency, (counts.get(p.currency) || 0) + 1);
const top = [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0];

const currency = cfg.currency || (top ? top[0] : 'USD');
const basis = cfg.currency ? 'requested' : top ? 'customer_pricing' : 'default';
const needed = [...new Set(pass1.companies.flatMap((c) => (c.price_points || []).map((p) => p.currency)))]
  .filter((c) => c !== currency)
  .sort();

const url = `${cfg.settings.fxUrl}?base=${currency}${needed.length ? '&symbols=' + needed.join(',') : ''}`;
return [{ json: { currency, basis, needed, url } }];
