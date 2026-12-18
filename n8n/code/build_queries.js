// Build queries per company: pricing, reviews, where it is based and sells (company), plus features when that is a priority.
const cfg = $('Config').first().json;
const topics = ['pricing', 'reviews', 'company'];
if (cfg.priorities.includes('features')) topics.push('features');

return cfg.companies.flatMap((c) =>
  topics.map((topic) => ({
    json: { company_index: c.index, topic, q: topic === 'company' ? `${c.name} headquarters countries markets served` : `${c.name} ${topic}` },
  })),
);
