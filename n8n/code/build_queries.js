// Build queries: "<name> pricing" and "<name> reviews" per company, plus "<name> features" when features is a priority.
const cfg = $('Config').first().json;
const topics = ['pricing', 'reviews'];
if (cfg.priorities.includes('features')) topics.push('features');

return cfg.companies.flatMap((c) =>
  topics.map((topic) => ({ json: { company_index: c.index, topic, q: `${c.name} ${topic}` } })),
);
