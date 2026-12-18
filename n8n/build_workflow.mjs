// Builds competitive-analysis.workflow.json from the Code node sources in ./code.
// Run: node n8n/build_workflow.mjs   (the JSON file is committed; re-run after editing ./code)
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const code = (name) => readFileSync(join(here, 'code', `${name}.js`), 'utf8');

export const WORKFLOW_ID = 'compAnalysisWf01';
export const CREDENTIALS = {
  trigger: { id: 'trigSecretCred01', name: 'Trigger secret' },
  callback: { id: 'callbackCred0001', name: 'Callback secret' },
  serper: { id: 'serperApiCred001', name: 'Serper' },
  bedrock: { id: 'bedrockApiCred01', name: 'Bedrock API key' },
};
const headerAuth = (cred) => ({ httpHeaderAuth: { ...cred } });
const WEBHOOK = "$('Webhook').first().json.body";

let x = 0;
const pos = (row = 0) => [(x += 220), 300 + row * 200];

const codeNode = (name, file, row = 0) => ({
  parameters: { jsCode: code(file) },
  name,
  type: 'n8n-nodes-base.code',
  typeVersion: 2,
  position: pos(row),
  onError: 'continueErrorOutput',
});

const callbackNode = (name, row, bodyExpr) => ({
  parameters: {
    method: 'POST',
    url: `={{ ${WEBHOOK}.callback_url }}`,
    authentication: 'genericCredentialType',
    genericAuthType: 'httpHeaderAuth',
    sendHeaders: true,
    headerParameters: { parameters: [{ name: 'X-Callback-Token', value: `={{ ${WEBHOOK}.callback_token }}` }] },
    sendBody: true,
    specifyBody: 'json',
    jsonBody: `={{ ${bodyExpr} }}`,
    options: { timeout: 10000 },
  },
  name,
  type: 'n8n-nodes-base.httpRequest',
  typeVersion: 4.2,
  position: pos(row),
  credentials: headerAuth(CREDENTIALS.callback),
  retryOnFail: true,
  maxTries: 3,
  waitBetweenTries: 2000,
});

const llmNode = (name, timeoutExpr) => ({
  parameters: {
    method: 'POST',
    url: '={{ $json.url }}',
    authentication: 'genericCredentialType',
    genericAuthType: 'httpHeaderAuth',
    sendHeaders: true,
    specifyHeaders: 'json',
    jsonHeaders: '={{ JSON.stringify($json.headers) }}',
    sendBody: true,
    specifyBody: 'json',
    jsonBody: '={{ JSON.stringify($json.body) }}',
    options: { timeout: timeoutExpr },
  },
  name,
  type: 'n8n-nodes-base.httpRequest',
  typeVersion: 4.2,
  position: pos(),
  credentials: headerAuth(CREDENTIALS.bedrock),
  retryOnFail: true,
  maxTries: 2,
  waitBetweenTries: 5000,
  onError: 'continueRegularOutput',
});

const nodes = [
  {
    parameters: {
      httpMethod: 'POST',
      path: 'competitive-analysis',
      authentication: 'headerAuth',
      responseMode: 'responseNode',
      options: {},
    },
    name: 'Webhook',
    type: 'n8n-nodes-base.webhook',
    typeVersion: 2,
    position: pos(),
    webhookId: '5d3b9a1e-6c1f-4f7e-9b1a-2c8e7f0a9d11',
    credentials: headerAuth(CREDENTIALS.trigger),
  },
  {
    parameters: {
      respondWith: 'json',
      responseBody: '={{ JSON.stringify({ accepted: true, execution_id: String($execution.id) }) }}',
      options: { responseCode: 202 },
    },
    name: 'Respond 202',
    type: 'n8n-nodes-base.respondToWebhook',
    typeVersion: 1.1,
    position: pos(),
  },
  codeNode('Config', 'config'),
  callbackNode('Callback: running', 0, "JSON.stringify({ event: 'running', execution_id: String($execution.id) })"),
  codeNode('Build queries', 'build_queries'),
  {
    parameters: {
      method: 'POST',
      url: 'https://google.serper.dev/search',
      authentication: 'genericCredentialType',
      genericAuthType: 'httpHeaderAuth',
      sendBody: true,
      specifyBody: 'json',
      jsonBody: "={{ JSON.stringify({ q: $json.q, num: $('Config').first().json.settings.resultsPerQuery }) }}",
      options: { timeout: 10000, batching: { batch: { batchSize: 5, batchInterval: 1000 } } },
    },
    name: 'Serper search',
    type: 'n8n-nodes-base.httpRequest',
    typeVersion: 4.2,
    position: pos(),
    credentials: headerAuth(CREDENTIALS.serper),
    onError: 'continueRegularOutput',
  },
  codeNode('Collect search', 'collect_search'),
  codeNode('URL list', 'url_list'),
  {
    parameters: {
      url: '={{ $json.url }}',
      sendHeaders: true,
      headerParameters: {
        parameters: [
          { name: 'User-Agent', value: 'Mozilla/5.0 (compatible; CompetitiveAnalysisPOC/1.0)' },
          { name: 'Accept', value: 'text/html,application/xhtml+xml;q=0.9,text/plain;q=0.8,*/*;q=0.5' },
          { name: 'Accept-Language', value: 'en-US,en;q=0.9' },
        ],
      },
      options: {
        timeout: 15000,
        batching: { batch: { batchSize: 3, batchInterval: 1000 } },
        response: { response: { fullResponse: true, neverError: true, responseFormat: 'text', outputPropertyName: 'data' } },
      },
    },
    name: 'Fetch pages',
    type: 'n8n-nodes-base.httpRequest',
    typeVersion: 4.2,
    position: pos(),
    onError: 'continueRegularOutput',
  },
  codeNode('Clean pages', 'clean_pages'),
  codeNode('Pass 1 prompts', 'pass1_prompts'),
  llmNode('LLM pass 1', "={{ $('Config').first().json.settings.pass1.timeoutMs }}"),
  codeNode('Check pass 1', 'check_pass1'),
  codeNode('FX request', 'fx_request'),
  {
    parameters: { url: '={{ $json.url }}', options: { timeout: 10000 } },
    name: 'FX rates',
    type: 'n8n-nodes-base.httpRequest',
    typeVersion: 4.2,
    position: pos(),
    retryOnFail: true,
    maxTries: 2,
    waitBetweenTries: 2000,
    onError: 'continueRegularOutput',
  },
  codeNode('Convert prices', 'convert_prices'),
  codeNode('Pass 2 prompt', 'pass2_prompt'),
  llmNode('LLM pass 2', "={{ $('Config').first().json.settings.pass2.timeoutMs }}"),
  codeNode('Validate result', 'validate_result'),
  callbackNode('Callback: completed', 0, 'JSON.stringify($json)'),
];
x = 1100;
nodes.push(
  { ...codeNode('Failure', 'failure', 2), onError: undefined },
  callbackNode('Callback: failed', 2, 'JSON.stringify($json)'),
);
for (const n of nodes) if (n.onError === undefined) delete n.onError;

const chain = [
  'Webhook', 'Respond 202', 'Config', 'Callback: running', 'Build queries', 'Serper search', 'Collect search',
  'URL list', 'Fetch pages', 'Clean pages', 'Pass 1 prompts', 'LLM pass 1', 'Check pass 1', 'FX request', 'FX rates', 'Convert prices', 'Pass 2 prompt',
  'LLM pass 2', 'Validate result', 'Callback: completed',
];
const link = (node) => ({ node, type: 'main', index: 0 });
const connections = {};
chain.slice(0, -1).forEach((name, i) => {
  connections[name] = { main: [[link(chain[i + 1])]] };
});
// Every Code node except Failure sends its error output to Failure.
for (const n of nodes) {
  if (n.type === 'n8n-nodes-base.code' && n.onError === 'continueErrorOutput') {
    connections[n.name].main[1] = [link('Failure')];
  }
}
connections['Failure'] = { main: [[link('Callback: failed')]] };

const workflow = {
  id: WORKFLOW_ID,
  name: 'Competitive analysis',
  nodes,
  connections,
  settings: {
    executionOrder: 'v1',
    executionTimeout: 480,
    saveDataErrorExecution: 'all',
    saveDataSuccessExecution: 'all',
    saveManualExecutions: true,
    callerPolicy: 'workflowsFromSameOwner',
  },
  pinData: {},
  active: false,
  meta: { templateCredsSetupCompleted: true },
  tags: [],
};

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  writeFileSync(join(here, 'competitive-analysis.workflow.json'), JSON.stringify(workflow, null, 2) + '\n');
  console.log(`Wrote ${nodes.length} nodes to n8n/competitive-analysis.workflow.json`);
}
export default workflow;
