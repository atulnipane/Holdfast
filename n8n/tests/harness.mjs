// Runs an n8n Code node's JavaScript outside n8n, with the globals it uses replaced by fakes.
// v0.8.1 test plan, cases N1-N2. Node's built-in test runner only: no packages.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const N8N = join(dirname(fileURLToPath(import.meta.url)), '..');

export function codeFromFile(rel) {
  return readFileSync(join(N8N, rel), 'utf8');
}

export function codeFromWorkflow(rel, nodeName) {
  const wf = JSON.parse(readFileSync(join(N8N, rel), 'utf8'));
  const nodes = Array.isArray(wf) ? wf : wf.nodes;
  const node = nodes.find(n => n.name === nodeName);
  if (!node) throw new Error(`no node ${nodeName} in ${rel}`);
  return node.parameters.jsCode;
}

// A fixed clock with the small part of Luxon's DateTime the nodes use.
export function clock({ weekday = 3, hour = 9, day = 18, stamp = '18 Nov 2026', iso = '2026-11-18' } = {}) {
  const dt = {
    weekday, hour, day,
    setZone() { return dt; },
    toFormat(fmt) {
      if (fmt === 'yyyy-MM-dd') return iso;
      if (fmt === 'yyyy-MM-dd HH:mm:ss') return `${iso} ${String(hour).padStart(2, '0')}:00:00`;
      if (fmt === "yyyy-MM-dd'T'HH:mm:ss") return `${iso}T${String(hour).padStart(2, '0')}:00:00`;
      return stamp;
    },
  };
  return dt;
}

// nodes: { 'Node Name': [json, json, ...] } for $('Node Name'); input: [json, ...] for $input.
export function run(code, { nodes = {}, input = [], now = clock(), env = {}, executionId = 'exec-1' } = {}) {
  const items = list => list.map(json => ({ json }));
  const $ = name => {
    if (!(name in nodes)) throw new Error(`Referenced node is unexecuted: ${name}`);
    const it = items(nodes[name]);
    return { first: () => it[0], all: () => it, item: it[0] };
  };
  const $input = { first: () => items(input)[0], all: () => items(input) };
  const fn = new Function('$', '$input', '$now', '$env', '$execution', `return (() => {\n${code}\n})();`);
  return fn($, $input, now, env, { id: executionId });
}
