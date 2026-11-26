// Picks the fetch from the time (Indian time) and sends the watchlist: Stock Names rows marked 'watch' (decision R3)
// v0.8: also sends each stock's sector_index column (the NSE index you chose for it; decision V8-F1)
// v0.10.0: also sends the core stocks: rows with status 'core' or stock_type 'core' (your portfolio outside Zerodha)
const now = $now.setZone('Asia/Kolkata');
const mode = now.weekday === 6 ? 'saturday' : (now.hour < 12 ? 'morning' : 'evening');
const rows = $input.all().map(i => i.json);
const isCore = r => String(r.status ?? '').trim().toLowerCase() === 'core' || String(r.stock_type ?? '').trim().toLowerCase() === 'core';
const core = [...new Set(rows.filter(isCore)
  .map(r => String(r.symbol ?? '').trim().toUpperCase()).filter(Boolean))];
const watchlist = [...new Set(rows
  .filter(r => String(r.status ?? '').trim().toLowerCase() === 'watch' && !isCore(r))
  .map(r => String(r.symbol ?? '').trim().toUpperCase()).filter(Boolean))];
const sectors = {};
for (const r of rows) {
  const sym = String(r.symbol ?? '').trim().toUpperCase();
  const idx = String(r.sector_index ?? '').trim();
  if (sym && idx) sectors[sym] = idx;
}
return [{ json: { mode, watchlist, core, sectors, holdings: true, wait: false } }];
