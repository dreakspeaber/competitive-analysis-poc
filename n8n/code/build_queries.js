// Build queries per company: "<name> pricing", "<name> reviews", "<name> headquarters" (home country and markets),
// plus "<name> features" when features is a priority.
const cfg = $('Config').first().json;
const topics = ['pricing', 'reviews', 'headquarters'];
if (cfg.priorities.includes('features')) topics.push('features');

return cfg.companies.flatMap((c) =>
  topics.map((topic) => ({ json: { company_index: c.index, topic, q: `${c.name} ${topic}` } })),
);
