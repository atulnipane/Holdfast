// Checks the sender and works out which command was sent
const msg = $('Telegram Trigger').first().json.message || {};
const cfg = $('Parse Config').first().json.config;

// Only your own chat ID may use this bot
const chatId = String(msg.chat?.id ?? '');
const authorized = !!cfg.chat_id && chatId === String(cfg.chat_id).trim();

// "/news@YourBot icicibank" -> command "/news", arg "ICICIBANK"
const parts = String(msg.text || '').trim().split(/\s+/);
const command = (parts[0] || '').toLowerCase().replace(/@.*$/, '');
const arg = (parts[1] || '').toUpperCase().replace(/[^A-Z0-9&\-]/g, '');

const loginUrl = `https://kite.zerodha.com/connect/login?v=3&api_key=${$env.KITE_API_KEY}`;
const link = `<a href="${loginUrl.replace(/&/g, '&amp;')}">👉 Tap here to log in to Kite</a>`;

const kiteCommands = ['/portfolio', '/alerts'];
const sheetCommands = ['/news', '/watch', '/unwatch', '/watchlist'];
const engineCommands = ['/size', '/stop', '/risk', '/review', '/why', '/reason', '/noreason', '/day', '/history', '/alertstats',
                        '/calendar', '/filings', '/results', '/mgmt', '/reports', '/full', '/card', '/thesis'];   // answered by the risk engine
const weeks = Math.max(1, Math.min(parseInt(parts[2], 10) || 1, 8));   // /synth STOCK [weeks], v0.8

let route = 'reply';
let text = '';
if (engineCommands.includes(command) || /^\/full_a\d+$/.test(command)) {   // /full_A12 carries its ID
  route = 'engine';
} else if (command === '/synth' && arg) {   // v0.8: news search in n8n, synthesis in the engine (Kite – Weekly Synthesis)
  route = 'synth';
} else if (command === '/synth') {
  text = 'Please add a stock symbol, for example:\n<code>/synth ASIANPAINT</code> or <code>/synth ASIANPAINT 3</code> (weeks, up to 8)';
} else if (kiteCommands.includes(command)) {
  route = 'kite';
} else if (sheetCommands.includes(command) && !(['/watch', '/unwatch'].includes(command) && !arg)) {
  route = 'sheet';
} else if (['/watch', '/unwatch'].includes(command)) {
  text = `Please add a stock symbol, for example:\n<code>${command} ICICIBANK</code>`;
} else if (command === '/login') {
  text = `🔑 <b>Kite login</b>\n${link}`;
} else {
  text = [
    '🤖 <b>Kite Monitor</b>',
    '',
    '<b>Portfolio</b>',
    '/portfolio · live snapshot of your holdings',
    '/alerts · check alert thresholds right now',
    '',
    '<b>News</b>',
    '/news · news digest for all your holdings',
    '/news SYMBOL · news for one stock',
    '/news watchlist · news digest for your watchlist',
    '',
    '<b>Watchlist</b>',
    '/watchlist · performance of stocks you watch',
    '/watch SYMBOL · add a stock to your watchlist',
    '/unwatch SYMBOL · remove it',
    '',
    '<b>Risk</b>',
    '/size STOCK AMOUNT STOP MAXRISK [@PRICE] · how many shares fit your risk',
    '   STOP: a price (843), a % (14%) or atr',
    '/stop STOCK PRICE · chart stop for your latest buy (or 14%, or clear)',
    '/risk · heat, largest risks, stops below breakeven',
    '/review · weekly review preview (today as the week\'s close)',
    '',
    '<b>Your journal</b>',
    '/noreason [STOCK] · orders that have no reason yet, with their references (T41)',
    '/reason T41 reason · record why for that order (once; up to 100 words)',
    '/why STOCK reason · why you bought (your latest buy order)',
    '/why STOCK sell reason · why you sold (your latest sale)',
    '/why STOCK · show the reasons you recorded',
    '/day DATE · your portfolio on any past date, e.g. /day 2024-06-14',
    '/history STOCK [days] · one timeline: trades, stops, alerts, news, filings, your reasons',
    '/alertstats [days] · which alerts were useful and which were noise',
    '',
    '<b>Filings and results</b>',
    '/calendar [days] · results dates, board meetings, ex-dates (next 7 days)',
    '/filings STOCK [days] · announcements (last 30 days)',
    '/results STOCK [quarters] · quarterly numbers with year-on-year change (last 4)',
    '',
    '<b>Analysis</b>',
    '/mgmt STOCK [quarters] · what management said, and their delivery record',
    '/reports STOCK [n] · the latest analyses (10)',
    '/full_A12 · the full analysis as a file (also /full STOCK mgmt)',
    '/synth STOCK [weeks] · weekly synthesis now: what happened, thesis, sector (1 week, up to 8)',
    '/thesis STOCK · check your reasons against the latest evidence',
    '/card [month] · monthly report card (last month; /card this, /card 2026-11)',
    '',
    '/login · get the Kite login link',
    '/help · show this list'
  ].join('\n');
}

return [{ json: {
  authorized, command, arg, weeks, chatId, replyTo: msg.message_id, route,
  isPortfolio: route === 'kite',
  isEngine: route === 'engine',
  needsSheet: route === 'sheet',
  text
} }];
