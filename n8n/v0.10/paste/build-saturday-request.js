// v0.8: the Saturday run: holdings and watchlist from Stock Names, with each stock's sector_index (decisions V8-3, V8-F1)
const rows = $input.all().map(i => i.json).filter(r => String(r.symbol ?? '').trim());
const stocks = rows.map(r => ({ symbol: String(r.symbol).trim().toUpperCase(), status: String(r.status ?? '').trim().toLowerCase(),
                               stock_type: String(r.stock_type ?? '').trim().toLowerCase() }));   // v0.10.0: core rows
const sectors = {};
for (const r of rows) {
  const s = String(r.sector_index ?? '').trim();
  if (s) sectors[String(r.symbol).trim().toUpperCase()] = s;
}
const now = $now.setZone('Asia/Kolkata');
return [{ json: { stocks, symbols: [], weeks: 1, sectors, chat_id: String($('Parse Config').first().json.config.chat_id ?? ''),
                  firstSaturday: now.day <= 7 } }];
