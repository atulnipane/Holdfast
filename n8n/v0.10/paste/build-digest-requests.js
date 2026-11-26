// Builds the weekly digest requests: holdings first, then core (v0.10.0), then watchlist
const cfg = $('Parse Config').first().json.config;
const norm = v => String(v ?? '').trim();
const num = v => { const n = parseFloat(String(v ?? '').replace(/[₹%,\s]/g, '')); return isNaN(n) ? null : n; };
const rows = $('Get Stock List').all().map(i => i.json).filter(x => norm(x.symbol));
const statusOf = x => norm(x.status).toLowerCase();
const isCore = x => statusOf(x) === 'core' || norm(x.stock_type).toLowerCase() === 'core';   // v0.10.0
const cleanName = n => (/^(loading|#n\/a)/i.test(norm(n)) ? '' : norm(n));
const perf = x => ({
  symbol: norm(x.symbol), name: cleanName(x.name), price: x.price, day_pct: x.day_pct,
  week_pct: x.week_pct, month_pct: x.month_pct, from_high_pct: x.from_high_pct
});

// Latest ALL% per stock from the EOD Log (no Kite login needed on Saturdays)
const normDate = v => {
  const s = norm(v);
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return s;
  const m = s.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  return m ? `${m[3]}-${m[2].padStart(2, '0')}-${m[1].padStart(2, '0')}` : '';
};
const latest = {};
for (const l of $('Get EOD Log').all().map(i => i.json)) {
  const d = normDate(l.date), s = norm(l.symbol);
  if (!d || !s || norm(l.section) !== 'holding') continue;
  if (!latest[s] || d >= latest[s].d) latest[s] = { d, v: l.overall_pnl_pct };
}

const held = rows.filter(x => ['held', ''].includes(statusOf(x)) && !isCore(x))
  .map(x => ({ ...perf(x), overall_pnl_pct: latest[norm(x.symbol)]?.v ?? '' }));
const core = rows.filter(isCore).map(perf);
const watch = rows.filter(x => statusOf(x) === 'watch' && !isCore(x))
  .map(perf)
  .sort((a, b) => (num(a.from_high_pct) ?? 0) - (num(b.from_high_pct) ?? 0)); // deepest pullback first

const out = [];
if (held.length) out.push({ json: { mode: 'digest', style: 'holdings', chatId: cfg.chat_id, stocks: held } });
if (core.length) out.push({ json: { mode: 'digest', style: 'core', chatId: cfg.chat_id, stocks: core } });
if (watch.length) out.push({ json: { mode: 'digest', style: 'watchlist', chatId: cfg.chat_id, stocks: watch } });
return out;