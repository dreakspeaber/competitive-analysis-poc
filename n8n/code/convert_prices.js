// Convert prices: turns every price point into the report currency with the day's reference rates.
// Prices whose currency has no rate keep their original amount, have converted_amount null, and are named in the limitations.
const pass1 = $('Check pass 1').first().json;
const req = $('FX request').first().json;
const fx = $input.first().json || {};
const PROVIDER = 'Frankfurter (European Central Bank reference rates)';

// Frankfurter answers { base, date, rates: { XXX: units of XXX per 1 base } }.
const rates = { [req.currency]: 1 };
const fxOk = !fx.error && fx.rates && typeof fx.rates === 'object' && fx.base === req.currency;
if (fxOk) {
  for (const [code, rate] of Object.entries(fx.rates)) {
    if (/^[A-Z]{3}$/.test(code) && typeof rate === 'number' && rate > 0) rates[code] = rate;
  }
}
const round = (n) => Math.round(n * 100) / 100;

const unconverted = new Set();
const companies = pass1.companies.map((c) => ({
  ...c,
  price_points: (c.price_points || []).map((p) => {
    const rate = rates[p.currency];
    if (!rate) unconverted.add(p.currency);
    const converted = rate ? round(p.amount / rate) : null;
    let monthly = null;
    if (converted !== null && p.period === 'month') monthly = converted;
    if (converted !== null && p.period === 'year') monthly = round(converted / 12);
    return { ...p, converted_amount: converted, converted_monthly: monthly };
  }),
}));

// Rates as "1 <currency> = x <report currency>", which reads more naturally in a report.
const shown = {};
for (const code of req.needed) if (rates[code]) shown[code] = Math.round((1 / rates[code]) * 1e6) / 1e6;

const pricing = {
  currency: req.currency,
  basis: req.basis,
  fx: {
    provider: PROVIDER,
    date: fxOk && typeof fx.date === 'string' ? fx.date : null,
    rates_to_report_currency: shown,
    error: req.needed.length && !fxOk ? String((fx.error && (fx.error.message || fx.error.description)) || 'no rates returned').slice(0, 200) : null,
  },
  unconverted: [...unconverted].sort(),
};

return [{ json: { ...pass1, companies, pricing } }];
