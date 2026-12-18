// Sample data for the Code node tests. No real keys or tokens.
export const payload = (over = {}) => ({
  job_id: '8f1c2d3e-0000-4000-8000-000000000001',
  callback_url: 'http://host.docker.internal:8000/internal/n8n/jobs/8f1c2d3e-0000-4000-8000-000000000001/events',
  callback_token: 'test-token-not-a-secret',
  company: { name: 'Acme CRM', website: 'acme.example' },
  competitors: [
    { name: 'Rival One', website: 'https://www.rival1.example/' },
    { name: 'Rival Two' },
  ],
  priorities: ['pricing', 'features'],
  ...over,
});

export const webhookItem = (over) => ({ headers: {}, params: {}, query: {}, body: payload(over) });

export const organic = (host, n = 3) =>
  Array.from({ length: n }, (_, i) => ({
    title: `Result ${i + 1} on ${host}`,
    link: `https://${host}/page-${i + 1}`,
    snippet: `Snippet ${i + 1} about ${host}`,
    position: i + 1,
  }));

const filler = 'Plans start at $25 per user per month. '.repeat(20);
export const html = (title, extra = '') =>
  `<html><head><title>${title}</title><meta name="description" content="About ${title}"><style>.x{}</style></head>` +
  `<body><nav>menu</nav><script>alert(1)</script><h1>${title}</h1><p>${filler}</p><p>${extra} &amp; more</p></body></html>`;

export const claude = (obj, over = {}) => ({
  id: 'msg_test',
  type: 'message',
  role: 'assistant',
  model: 'claude-opus-5-5',
  content: [{ type: 'thinking', thinking: '', signature: 'x' }, { type: 'text', text: JSON.stringify(obj) }],
  stop_reason: 'end_turn',
  usage: { input_tokens: 1000, output_tokens: 200 },
  ...over,
});
