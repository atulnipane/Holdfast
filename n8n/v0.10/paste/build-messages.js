// Builds the Telegram messages: one per stock (fall) or a combined digest (holdings / watchlist / single)
const prepared = $('Prepare Articles').all();
// v0.8: archive-only runs (the weekly synthesis news search) archive their articles but send no message
if (prepared.length && prepared.every(p => p.json.style === 'archive')) return [];
const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const attr = s => esc(s).replace(/"/g, '&quot;');
const num = v => { const n = parseFloat(String(v ?? '').replace(/[₹%,\s]/g, '')); return isNaN(n) ? null : n; };
const pct1 = v => { const n = num(v); return n === null ? '–' : (n > 0 ? '+' : '') + n.toFixed(1); };
const pct = v => { const n = num(v); return n === null ? '–' : (n > 0 ? '+' : '') + n.toFixed(1) + '%'; };
const pad = (s, w, right) => { s = String(s); if (s.length > w) s = s.slice(0, w); return right ? s.padStart(w) : s.padEnd(w); };
const stamp = $now.toFormat('d LLL yyyy');

// Read each AI reply: summary text + which sources it used
const stocks = $input.all().map((it, idx) => {
  const s = prepared[idx].json;
  const aiFailed = typeof it.json.text !== 'string';
  let summary = aiFailed ? '' : it.json.text.trim();
  let used = null;
  const m = summary.match(/SOURCES:\s*([^\n]*)\s*$/i);
  if (m) { summary = summary.slice(0, m.index).trim(); used = (m[1].match(/\d+/g) || []).map(Number); }

  const all = (s.sources || []).map((src, n) => ({ ...src, n: n + 1 }));
  let list = all, heading = '<i>Sources used:</i>';
  if (aiFailed) {
    summary = all.length ? '⚠️ AI summary unavailable right now. Articles found:' : '⚠️ AI summary unavailable right now.';
    heading = '';
  } else if (used && used.length) {
    const picked = all.filter(x => used.includes(x.n));
    if (picked.length) list = picked;
  } else if (used) {
    heading = s.mode === 'digest' ? '<i>Articles checked:</i>' : '<i>Articles checked (none clearly explained the move):</i>';
  }
  if (!summary) summary = s.mode === 'digest' ? 'No significant news in the last 2 weeks.' : 'No clear news found for this move.';
  const links = list.map((x, k) => `${k + 1}. <a href="${attr(x.url)}">${esc(x.title)}</a> · ${x.date ? esc(x.date) : '<i>no date</i>'}`);
  return { ...s, summary, heading, links, model: typeof it.json.model === 'string' ? it.json.model : '' };
});
if (!stocks.length) return [];

const first = stocks[0];
const chatId = first.chatId;

// ---------- Fall mode: one message per stock (EOD research) ----------
if (first.mode !== 'digest') {
  return stocks.map(s => {
    const lines = [
      `🔎 <b>${esc(s.symbol)}</b>${s.name ? ' (' + esc(s.name) + ')' : ''}: ${s.day_change_pct}% ${s.section === 'position' ? 'since entry' : 'today'}`,
      '', esc(s.summary)
    ];
    if (s.links.length) { lines.push(''); if (s.heading) lines.push(s.heading); lines.push(...s.links); }
    else lines.push('', 'No recent news articles found.');
    if (s.model) lines.push('', `<i>via ${esc(s.model)}</i>`);
    return { json: { chatId: s.chatId, text: lines.join('\n') } };
  });
}

// ---------- Digest mode ----------
// One digest per style (holdings / core / watchlist / single), in the order they arrive,
// so a single call can safely produce several separate digests.
const groups = [];
for (const s of stocks) {
  let g = groups.find(x => x.style === s.style);
  if (!g) { g = { style: s.style, stocks: [] }; groups.push(g); }
  g.stocks.push(s);
}

const LIMIT = 3800;
const output = [];

// One stock card: title, performance line, 52-week-high line, then news
// fields: which performance values to show; collapsed: news in a tap-to-expand block
const card = (s, fields, collapsed) => {
  const price = num(s.price);
  const labels = { day: ['Day', s.day_pct], week: ['1W', s.week_pct], month: ['1M', s.month_pct] };
  const perf = [price !== null ? `₹${price.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : '',
    ...fields.map(f => num(labels[f][1]) !== null ? `${labels[f][0]} ${pct(labels[f][1])}` : '')].filter(Boolean).join(' · ');
  const fromHigh = num(s.from_high_pct);
  const b = [`▸ <b>${esc(s.symbol)}</b>${s.name ? ' · ' + esc(s.name) : ''}`];
  if (perf) b.push(perf);
  if (fromHigh !== null) b.push(fromHigh < 0 ? `📍 ${Math.abs(fromHigh).toFixed(1)}% below 52-week high` : '📍 at its 52-week high');
  const news = [esc(s.summary)];
  if (s.links.length) { news.push(''); if (s.heading) news.push(s.heading); news.push(...s.links); }
  b.push(collapsed ? `<blockquote expandable>${news.join('\n')}</blockquote>` : news.join('\n'));
  return b.join('\n');
};

for (const g of groups) {
  const style = g.style;
  const list = g.stocks;
  const blocks = [];
  let header;

  if (style === 'holdings') {
    // Table at the top (returns + your P&L), then collapsible cards (price, day, 52-week high)
    header = `💼 <b>HOLDINGS DIGEST</b> · ${stamp}\n<i>Last 14 days</i>`;
    const head = pad('STOCK', 10) + pad('1W%', 7, true) + pad('1M%', 7, true) + pad('ALL%', 8, true);
    const rows = list.map(s => pad(s.symbol, 10) + pad(pct1(s.week_pct), 7, true) + pad(pct1(s.month_pct), 7, true) + pad(pct1(s.overall_pnl_pct), 8, true));
    blocks.push(`<pre>${esc([head, '-'.repeat(32), ...rows].join('\n'))}</pre>`);
    for (const s of list) blocks.push(card(s, ['day'], true));
  } else if (style === 'core') {
    // v0.10.0: your core portfolio (outside Zerodha): no P&L table, full performance line, collapsible news
    header = `🏛 <b>CORE DIGEST</b> · ${stamp}\n<i>Last 14 days</i>`;
    for (const s of list) blocks.push(card(s, ['day', 'week', 'month'], true));
  } else if (style === 'single') {
    // One stock via /news SYMBOL: full performance line, news shown open
    header = `📰 <b>STOCK NEWS</b> · ${stamp}\n<i>Last 14 days</i>`;
    for (const s of list) blocks.push(card(s, ['day', 'week', 'month'], false));
  } else {
    // Watchlist: no table, full performance line on each card, collapsible news
    header = `👀 <b>WATCHLIST DIGEST</b> · ${stamp}\n<i>Last 14 days</i>`;
    for (const s of list) blocks.push(card(s, ['day', 'week', 'month'], true));
  }
  if (list[0].footer) blocks.push(`<i>${esc(list[0].footer)}</i>`);
  // Which models wrote the summaries, e.g. "Summaries by groq/model-a (4), gemini/model-b (1)"
  const counts = {};
  for (const s of list) if (s.model) counts[s.model] = (counts[s.model] || 0) + 1;
  const credit = Object.entries(counts).map(([m, n]) => `${m} (${n})`).join(', ');
  if (credit) blocks.push(`<i>Summaries by ${esc(credit)}</i>`);

  // Split into Telegram-sized parts, only between blocks
  const parts = [];
  let cur = [];
  for (const b of blocks) {
    if (cur.length && [header, ...cur, b].join('\n\n').length > LIMIT) { parts.push(cur); cur = []; }
    cur.push(b);
  }
  if (cur.length) parts.push(cur);
  parts.forEach((p, i) => {
    const h = parts.length > 1 ? `${header} · <i>part ${i + 1}/${parts.length}</i>` : header;
    output.push({ json: { chatId: list[0].chatId || chatId, text: [h, ...p].join('\n\n') } });
  });
}
return output;