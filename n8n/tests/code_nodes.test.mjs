// v0.8.1 test plan, case N2: the v0.7 and v0.8 Code nodes with normal, empty and failing inputs.
// Guide v4: section 7 (Journal Log), 10.4 (Weekly synthesis failed), 14.4 (archive-only mode, sector column).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { clock, codeFromFile, codeFromWorkflow, run } from './harness.mjs';

const SYNTH = 'v0.8/new-workflows/Kite – Weekly Synthesis.json';
const JLOG = 'v0.7/new-workflows/Kite – Journal Log.json';

// ---------- Kite – Journal Log ----------

const prepare = codeFromFile('v0.7/paste/prepare-failure-df4.js');   // the live node since DF-4 (20 Nov)
const decide = codeFromWorkflow(JLOG, 'Decide Warning');
const called = { text: 'Stop check', workflow: 'Kite – Stop Check', kind: 'stop_check', chatId: '123' };

test('Journal Log: the engine did not answer → kept as waiting and resent later', () => {
  const [o] = run(prepare, { nodes: { 'When Called': [called] }, input: [{ error: { message: 'connect ECONNREFUSED' } }] });
  assert.equal(o.json.status, 'waiting');
  assert.equal(o.json.engine_kept, false);
  assert.equal(o.json.error, 'connect ECONNREFUSED');
  assert.equal(JSON.parse(o.json.payload).text, 'Stop check');
  assert.equal(o.json.failed_day, '2026-11-18');
});

test('Journal Log: the engine answered ok:false → engine_kept, not resent', () => {
  const [o] = run(prepare, { nodes: { 'When Called': [called] },
    input: [{ ok: false, error: 'database is locked', failure_id: 'F9', saved_for_replay: true }] });
  assert.equal(o.json.status, 'engine_kept');
  assert.match(o.json.error, /database is locked \(engine failure ID F9\)/);
});

test('Journal Log: an engine that could not even save for replay says so; HTML is escaped', () => {
  const [o] = run(prepare, { nodes: { 'When Called': [{ ...called, text: '<b>x</b>' }] },
    input: [{ ok: false, error: '<script>', saved_for_replay: false }] });
  assert.match(o.json.error, /&lt;script&gt;.*could NOT save it for replay/);
});

test('Journal Log: empty input does not crash', () => {
  const [o] = run(prepare, { nodes: { 'When Called': [{}] }, input: [{}] });
  assert.equal(o.json.status, 'waiting');
  assert.equal(o.json.error, 'the risk engine did not answer');
});

test('Journal Log: at most 3 warnings a day', () => {
  const f = { chatId: '123', key: 'k' };
  const warned = n => Array.from({ length: n }, (_, i) => ({ key: `k${i}`, warned: 'yes' }));
  for (const [n, expect] of [[0, true], [2, true], [3, false], [7, false]]) {
    const [o] = run(decide, { nodes: { 'Prepare Failure': [f] }, input: warned(n) });
    assert.equal(o.json.warn, expect, `${n} warned today`);
  }
  const [noChat] = run(decide, { nodes: { 'Prepare Failure': [{ chatId: '' }] }, input: [] });
  assert.equal(noChat.json.warn, false);
});

// ---------- Kite – Filings Fetch: Build Fetch Request (v0.8) ----------

const fetchReq = codeFromFile('v0.8/paste/build-fetch-request.js');

test('Build Fetch Request: mode from the clock, watchlist and sector column', () => {
  const rows = [{ symbol: 'asianpaint', status: 'held', sector_index: 'Nifty Pharma' }, { symbol: 'INFY', status: 'watch' },
                { symbol: 'infy ', status: ' Watch ', sector_index: ' Nifty Financial Services ' }, { symbol: '', status: 'watch' }];
  const [m] = run(fetchReq, { input: rows, now: clock({ weekday: 3, hour: 8 }) });
  assert.equal(m.json.mode, 'morning');
  assert.deepEqual(m.json.watchlist, ['INFY']);
  assert.deepEqual(m.json.sectors, { ASIANPAINT: 'Nifty Pharma', INFY: 'Nifty Financial Services' });
  assert.equal(run(fetchReq, { input: rows, now: clock({ weekday: 3, hour: 16 }) })[0].json.mode, 'evening');
  assert.equal(run(fetchReq, { input: rows, now: clock({ weekday: 6, hour: 8 }) })[0].json.mode, 'saturday');
});

test('Build Fetch Request: an empty sheet gives an empty watchlist', () => {
  const [m] = run(fetchReq, { input: [] });
  assert.deepEqual(m.json.watchlist, []);
  assert.deepEqual(m.json.sectors, {});
});

// ---------- Kite – Stock Research: Build Messages (v0.8 archive-only mode) ----------

test('Build Messages: an archive-only run sends no message', () => {
  const code = codeFromFile('v0.8/paste/build-messages.js');
  const out = run(code, { nodes: { 'Prepare Articles': [{ style: 'archive' }, { style: 'archive' }] }, input: [{ text: 'x' }, { text: 'y' }] });
  assert.deepEqual(out, []);
});

// ---------- Kite – Weekly Synthesis ----------

test('Build Saturday Request: stocks, sectors, chat and the first Saturday', () => {
  const code = codeFromWorkflow(SYNTH, 'Build Saturday Request');
  const rows = [{ symbol: 'asianpaint', status: 'Held', sector_index: 'Nifty Pharma' }, { symbol: ' ', status: 'watch' },
                { symbol: 'INFY', status: 'watch' }];
  const [o] = run(code, { input: rows, nodes: { 'Parse Config': [{ config: { chat_id: 42 } }] }, now: clock({ day: 5 }) });
  assert.deepEqual(o.json.stocks, [{ symbol: 'ASIANPAINT', status: 'held' }, { symbol: 'INFY', status: 'watch' }]);
  assert.deepEqual(o.json.sectors, { ASIANPAINT: 'Nifty Pharma' });
  assert.equal(o.json.chat_id, '42');
  assert.equal(o.json.firstSaturday, true);
  assert.equal(run(code, { input: rows, nodes: { 'Parse Config': [{ config: {} }] }, now: clock({ day: 8 }) })[0].json.firstSaturday, false);
});

test('Build Manual Request: /synth caps weeks at 8 and asks for fresh weeks', () => {
  const code = codeFromWorkflow(SYNTH, 'Build Manual Request');
  for (const [weeks, expect] of [[3, 3], [99, 8], [0, 1], ['x', 1], [undefined, 1]]) {
    const [o] = run(code, { input: [{ symbols: ['asianpaint'], weeks, chatId: 1 }] });
    assert.equal(o.json.weeks, expect, String(weeks));
    assert.deepEqual(o.json.symbols, ['ASIANPAINT']);
    assert.equal(o.json.fresh, true);
  }
  assert.deepEqual(run(code, { input: [{ symbol: ' mobikwik ' }] })[0].json.symbols, ['MOBIKWIK']);
  assert.deepEqual(run(code, { input: [{}] })[0].json.symbols, []);
});

test('News Search Input: archive-only search for the thin stocks', () => {
  const code = codeFromWorkflow(SYNTH, 'News Search Input');
  const [o] = run(code, { nodes: { Prepare: [{ chat_id: '1', search: ['ASIANPAINT', 'INFY'] }] } });
  assert.equal(o.json.style, 'archive');
  assert.deepEqual(o.json.stocks, [{ symbol: 'ASIANPAINT' }, { symbol: 'INFY' }]);
});

test('Split Messages: one message per item; a failure is reported, never silent', () => {
  const code = codeFromWorkflow(SYNTH, 'Split Messages');
  const nodes = { Prepare: [{ chat_id: '9' }] };
  assert.deepEqual(run(code, { nodes, input: [{ ok: true, messages: ['a', 'b'] }] }).map(x => x.json.text), ['a', 'b']);
  assert.deepEqual(run(code, { nodes, input: [{ ok: true }] }), []);
  for (const bad of [{ ok: false, message: 'Gemini <busy>' }, { error: { message: 'timeout' } }, {}]) {
    const [o] = run(code, { nodes, input: [bad] });
    assert.match(o.json.text, /⚠️ <b>Weekly synthesis failed<\/b>/);
    assert.ok(!o.json.text.includes('<busy>'));
  }
});

test('Off Message: /synth while switched off says so; the Saturday run stays silent', () => {
  const code = codeFromWorkflow(SYNTH, 'Off Message');
  const [o] = run(code, { nodes: { 'Build Manual Request': [{ chat_id: '5' }] } });
  assert.match(o.json.text, /switched off/);
  assert.deepEqual(run(code, { nodes: {} }), []);
});

test('Synth Input (Telegram Commands): passes the cleaned symbol and weeks on', () => {
  const code = codeFromWorkflow('v0.8/paste/telegram-commands-v08.json', 'Synth Input');
  const [o] = run(code, { nodes: { 'Route Command': [{ arg: 'ASIANPAINT', weeks: 3, chatId: '1' }] } });
  assert.deepEqual(o.json, { symbols: ['ASIANPAINT'], weeks: 3, chatId: '1' });
});
