// Sync step 1: update status/last_seen for rows already in Stock Names
// v0.10.0: core rows (status 'core' or stock_type 'core', your portfolio outside Zerodha) are never touched
const p = $('Get Portfolio').first().json;
const today = p.today;

// What you hold right now: all holdings + today's delivery (CNC) buys, no intraday
const current = new Set(p.items
  .filter(i => i.section === 'holding' || (i.section === 'position' && i.product === 'CNC' && i.quantity > 0))
  .map(i => i.symbol));

const rows = $('Get Stock List').all().map(i => i.json).filter(r => String(r.symbol ?? '').trim());
const updates = [];
for (const r of rows) {
  const symbol = String(r.symbol).trim();
  const status = String(r.status ?? '').trim().toLowerCase();
  const type = String(r.stock_type ?? '').trim().toLowerCase();
  if (status === 'core' || type === 'core') continue;   // v0.10.0: not in Kite by design; never 'held' or 'sold'
  if (current.has(symbol)) {
    // held (also flips 'watch' or 'sold' to 'held' when you buy it)
    if (status !== 'held' || String(r.last_seen ?? '').trim() !== today) {
      updates.push({ symbol, status: 'held', last_seen: today });
    }
  } else if ((status === 'held' || status === '') && current.size > 0) {
    // no longer held -> sold (skipped if Kite returned nothing, as a safety net)
    updates.push({ symbol, status: 'sold' });
  }
  // 'watch' rows you don't hold are never touched
}
return updates.map(u => ({ json: u }));