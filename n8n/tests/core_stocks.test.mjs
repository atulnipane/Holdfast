// v0.10.0 test plan, cases CK11-CK14: the n8n code for core stocks (paste files in n8n/v0.10/paste/).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { clock, codeFromFile, run } from './harness.mjs';

const ROWS = [
  { symbol: 'ASIANPAINT', status: 'held', sector_index: 'Nifty Pharma' },
  { symbol: 'coreco', status: 'core', stock_type: 'core', sector_index: 'Nifty Defence' },
  { symbol: 'TYPEONLY', status: '', stock_type: 'Core' },
  { symbol: 'INFY', status: 'watch' },
  { symbol: 'OLD', status: 'sold' },
];

// ---------- CK11: Filings Fetch, Build Fetch Request ----------

test('CK11 the core list is sent, separate from the watchlist; sectors kept', () => {
  const [o] = run(codeFromFile('v0.10/paste/build-fetch-request.js'), { input: ROWS, now: clock({ weekday: 3, hour: 16 }) });
  assert.deepEqual(o.json.core, ['CORECO', 'TYPEONLY']);
  assert.deepEqual(o.json.watchlist, ['INFY']);
  assert.equal(o.json.sectors.CORECO, 'Nifty Defence');
  assert.equal(o.json.mode, 'evening');
});

test('CK11 a row marked watch but typed core is core, not watchlist', () => {
  const [o] = run(codeFromFile('v0.10/paste/build-fetch-request.js'), { input: [{ symbol: 'BOTH', status: 'watch', stock_type: 'core' }] });
  assert.deepEqual(o.json.core, ['BOTH']);
  assert.deepEqual(o.json.watchlist, []);
});

test('CK11 no core rows sends an empty list (which clears the remembered one)', () => {
  const [o] = run(codeFromFile('v0.10/paste/build-fetch-request.js'), { input: [{ symbol: 'A', status: 'watch' }] });
  assert.deepEqual(o.json.core, []);
});

// ---------- CK12: EOD Report, Find Status Changes ----------

function statusChanges(rows, holdings) {
  return run(codeFromFile('v0.10/paste/find-status-changes.js'), {
    nodes: {
      'Get Portfolio': [{ today: '2026-11-26', items: holdings.map(s => ({ section: 'holding', symbol: s })) }],
      'Get Stock List': rows,
    },
  }).map(x => x.json);
}

test('CK12 core rows are never changed, even when not in Kite', () => {
  const out = statusChanges(ROWS, ['ASIANPAINT']);
  assert.ok(!out.some(u => ['coreco', 'TYPEONLY'].includes(u.symbol)));
});

test('CK12 other rows behave as before', () => {
  const out = statusChanges([{ symbol: 'GONE', status: 'held' }, { symbol: 'NEW', status: 'watch' }, { symbol: 'KEEP', status: 'held', last_seen: '2026-11-26' }],
    ['NEW', 'KEEP']);
  assert.deepEqual(out, [{ symbol: 'GONE', status: 'sold' }, { symbol: 'NEW', status: 'held', last_seen: '2026-11-26' }]);
});

// ---------- CK13: Weekly Digest and Stock Research ----------

test('CK13 three digests in the order holdings, core, watchlist', () => {
  const out = run(codeFromFile('v0.10/paste/build-digest-requests.js'), {
    nodes: { 'Parse Config': [{ config: { chat_id: '1' } }], 'Get Stock List': ROWS, 'Get EOD Log': [] },
  }).map(x => x.json);
  assert.deepEqual(out.map(o => o.style), ['holdings', 'core', 'watchlist']);
  assert.deepEqual(out[0].stocks.map(s => s.symbol), ['ASIANPAINT']);              // TYPEONLY (status '') is core, not held
  assert.deepEqual(out[1].stocks.map(s => s.symbol), ['coreco', 'TYPEONLY']);
});

test('CK13 Build Messages renders the core digest', () => {
  const stock = { symbol: 'CORECO', name: 'Core Co', price: '100', day_pct: '1', week_pct: '2', month_pct: '3', from_high_pct: '-5',
                  mode: 'digest', style: 'core', chatId: '1' };
  const out = run(codeFromFile('v0.10/paste/build-messages.js'), {
    nodes: { 'Prepare Articles': [{ ...stock, articles: [], links: [] }] },
    input: [{ text: 'Orders grew.\nSOURCES: 1' }],
  });
  assert.equal(out.length, 1);
  assert.match(out[0].json.text, /🏛 <b>CORE DIGEST<\/b>/);
  assert.match(out[0].json.text, /CORECO/);
});

// ---------- CK14: Weekly Synthesis, Build Saturday Request ----------

test('CK14 each row\'s stock_type reaches the engine', () => {
  const [o] = run(codeFromFile('v0.10/paste/build-saturday-request.js'), {
    input: ROWS, nodes: { 'Parse Config': [{ config: { chat_id: '1' } }] }, now: clock({ day: 28 }),
  });
  const bySym = Object.fromEntries(o.json.stocks.map(s => [s.symbol, s]));
  assert.equal(bySym.CORECO.stock_type, 'core');
  assert.equal(bySym.CORECO.status, 'core');
  assert.equal(bySym.TYPEONLY.stock_type, 'core');
  assert.equal(bySym.ASIANPAINT.stock_type, '');
});
