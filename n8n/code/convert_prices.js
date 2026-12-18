// Convert prices: puts every price into the customer's currency at the fixed reference rates in Config.
// No rate service is called. The rates used are returned so the report can print them.
const cfg = $('Config').first().json;
const { companies } = $input.first().json;
const FX = cfg.settings.fx;
const COUNTRY_CURRENCY = {
  'united states': 'USD', usa: 'USD', us: 'USD', india: 'INR', 'united kingdom': 'GBP', uk: 'GBP', england: 'GBP',
  germany: 'EUR', france: 'EUR', netherlands: 'EUR', ireland: 'EUR', spain: 'EUR', italy: 'EUR', belgium: 'EUR',
  austria: 'EUR', finland: 'EUR', portugal: 'EUR', estonia: 'EUR', greece: 'EUR', japan: 'JPY', china: 'CNY',
  australia: 'AUD', canada: 'CAD', 'new zealand': 'NZD', singapore: 'SGD', 'hong kong': 'HKD', switzerland: 'CHF',
  sweden: 'SEK', norway: 'NOK', denmark: 'DKK', poland: 'PLN', 'czech republic': 'CZK', czechia: 'CZK', israel: 'ILS',
  'united arab emirates': 'AED', uae: 'AED', 'saudi arabia': 'SAR', brazil: 'BRL', mexico: 'MXN', 'south africa': 'ZAR',
  'south korea': 'KRW', korea: 'KRW', indonesia: 'IDR', philippines: 'PHP', malaysia: 'MYR', thailand: 'THB', turkey: 'TRY',
};
const round = (n) => Math.round(n * 100) / 100;

// The customer's currency: the one its own prices are shown in, else its home country's, else USD.
const customer = companies.find((c) => c.role === 'customer');
const counts = {};
for (const p of customer.prices) counts[p.currency] = (counts[p.currency] || 0) + 1;
const shown = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
const home = COUNTRY_CURRENCY[String(customer.market.headquarters_country || '').trim().toLowerCase()];
let base = 'USD';
let reason = `${customer.name} shows no prices and its home country is unknown, so USD is used`;
if (shown && FX.perUsd[shown[0]]) {
  base = shown[0];
  reason = `${customer.name} lists its prices in ${base}`;
} else if (home && FX.perUsd[home]) {
  base = home;
  reason = `${customer.name} is based in ${customer.market.headquarters_country}`;
}

const rates = {};
const unconverted = new Set();
const plans = [];
for (const c of companies) {
  for (const p of c.prices) {
    const known = FX.perUsd[p.currency];
    const rate = known ? FX.perUsd[base] / known : null; // units of base per 1 unit of p.currency
    if (known && p.currency !== base) rates[p.currency] = Number(rate.toPrecision(6));
    if (!known) unconverted.add(p.currency);
    const inBase = rate === null ? null : round(p.amount * rate);
    plans.push({
      company: c.name,
      plan: p.plan,
      amount: p.amount,
      currency: p.currency,
      period: p.period,
      unit: p.unit,
      amount_in_base: inBase,
      monthly_in_base: inBase === null ? null : p.period === 'month' ? inBase : p.period === 'year' ? round(inBase / 12) : null,
      source_url: p.source_url,
    });
  }
}

return [{
  json: {
    pricing: {
      base_currency: base,
      base_currency_reason: reason,
      rates: { as_of: FX.asOf, per_one_unit_in_base: rates, note: 'Fixed reference rates, not live market rates.' },
      plans,
      unconverted_currencies: [...unconverted],
    },
  },
}];
