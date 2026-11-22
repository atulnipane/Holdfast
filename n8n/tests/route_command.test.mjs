// v0.8.1 test plan, case N1: Route Command (Kite – Telegram Commands).
// Guide v4: Appendix A (every command), section 14.5 (only your chat ID gets answers).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { codeFromFile, run } from './harness.mjs';

const CODE = codeFromFile('route_command.js');
const CHAT = '123456';

function route(text, chatId = CHAT) {
  const [out] = run(CODE, {
    nodes: { 'Telegram Trigger': [{ message: { text, chat: { id: Number(chatId) }, message_id: 7 } }],
             'Parse Config': [{ config: { chat_id: CHAT } }] },
    env: { KITE_API_KEY: 'kite-key' },
  });
  return out.json;
}

const ENGINE = ['/size', '/stop', '/risk', '/review', '/why', '/reason', '/noreason', '/day', '/history', '/alertstats',
                '/calendar', '/filings', '/results', '/mgmt', '/reports', '/full', '/card', '/thesis'];

test('every engine command goes to the engine', () => {
  for (const c of [...ENGINE, '/full_A12', '/full_a7']) {
    const r = route(`${c} ASIANPAINT 1`);
    assert.equal(r.route, 'engine', c);
    assert.equal(r.isEngine, true, c);
  }
});

test('Kite and sheet commands go to their routes', () => {
  assert.equal(route('/portfolio').route, 'kite');
  assert.equal(route('/alerts').route, 'kite');
  for (const c of ['/news', '/news ASIANPAINT', '/news watchlist', '/watchlist', '/watch ICICIBANK', '/unwatch ICICIBANK']) {
    assert.equal(route(c).route, 'sheet', c);
  }
});

test('/watch and /unwatch without a symbol ask for one', () => {
  for (const c of ['/watch', '/unwatch']) {
    const r = route(c);
    assert.equal(r.route, 'reply');
    assert.match(r.text, /Please add a stock symbol/);
  }
});

test('/synth gets its own route and caps weeks at 8', () => {
  const cases = [['/synth ASIANPAINT', 1], ['/synth ASIANPAINT 3', 3], ['/synth ASIANPAINT 8', 8], ['/synth ASIANPAINT 50', 8],
                 ['/synth ASIANPAINT 0', 1], ['/synth ASIANPAINT -4', 1], ['/synth ASIANPAINT abc', 1]];
  for (const [text, weeks] of cases) {
    const r = route(text);
    assert.equal(r.route, 'synth', text);
    assert.equal(r.weeks, weeks, text);
    assert.equal(r.arg, 'ASIANPAINT');
  }
  const none = route('/synth');
  assert.equal(none.route, 'reply');
  assert.match(none.text, /up to 8/);
});

test('symbols are cleaned: upper case, A-Z 0-9 & and - only', () => {
  assert.equal(route('/news m&m').arg, 'M&M');
  assert.equal(route('/news asianpaint-be').arg, 'ASIANPAINT-BE');
  assert.equal(route('/news <b>x</b>').arg, 'BXB');
  assert.equal(route('/news@MyBot icicibank').command, '/news');
});

test('another chat is not authorized; an empty configured chat ID authorizes no one', () => {
  assert.equal(route('/risk', CHAT).authorized, true);
  assert.equal(route('/risk', '999').authorized, false);
  const [out] = run(CODE, {
    nodes: { 'Telegram Trigger': [{ message: { text: '/risk', chat: { id: 0 } } }], 'Parse Config': [{ config: { chat_id: '' } }] },
    env: { KITE_API_KEY: 'k' },
  });
  assert.equal(out.json.authorized, false);
});

test('/help lists every command; unknown commands get the help text', () => {
  const help = route('/help').text;
  const listed = [...ENGINE.filter(c => c !== '/full'), '/full_A12', '/synth', '/portfolio', '/alerts', '/news', '/watchlist',
                  '/watch', '/unwatch', '/login', '/help'];
  for (const c of listed) assert.ok(help.includes(c), `help is missing ${c}`);
  assert.equal(route('/nonsense').text, help);
});

test('/login gives the link with the API key, HTML-escaped', () => {
  const r = route('/login');
  assert.match(r.text, /api_key=kite-key/);
  assert.match(r.text, /v=3&amp;api_key/);
});

test('a message without text does not crash', () => {
  const [out] = run(CODE, {
    nodes: { 'Telegram Trigger': [{}], 'Parse Config': [{ config: { chat_id: CHAT } }] }, env: { KITE_API_KEY: 'k' },
  });
  assert.equal(out.json.command, '');
  assert.equal(out.json.authorized, false);
});
