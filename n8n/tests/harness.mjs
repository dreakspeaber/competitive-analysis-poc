// Runs a Code node's jsCode the way n8n's JS task runner does: an async function body in a fresh
// vm context (no require, no URL, no fetch), with $input, $() and $execution.
import vm from 'node:vm';
import workflow from '../build_workflow.mjs';

export const nodeCode = (name) => {
  const node = workflow.nodes.find((n) => n.name === name);
  if (!node) throw new Error(`no node named ${name}`);
  return node.parameters.jsCode;
};

const wrap = (items) => items.map((json) => ({ json }));

/**
 * @param {string} name   Code node name
 * @param {object[]} input  json of the input items
 * @param {Record<string, object[]>} nodes  json of other nodes' output items, by node name
 */
export async function runNode(name, input, nodes = {}) {
  const inputItems = wrap(input);
  const ref = (n) => {
    if (!(n in nodes)) throw new Error(`test gave no output for node "${n}"`);
    const items = wrap(nodes[n]);
    return { all: () => items, first: () => items[0], last: () => items[items.length - 1] };
  };
  const context = vm.createContext({
    $input: { all: () => inputItems, first: () => inputItems[0], last: () => inputItems[inputItems.length - 1] },
    $: ref,
    $execution: { id: '4242' },
    Buffer, setTimeout, clearTimeout, TextEncoder, TextDecoder, btoa, atob,
  });
  const out = await vm.runInContext(`(async () => {\n${nodeCode(name)}\n})()`, context, { timeout: 5000 });
  if (!Array.isArray(out)) throw new Error(`${name} did not return an array`);
  return out.map((i) => JSON.parse(JSON.stringify(i.json)));
}
