"""v0.8 sector context: NSE's daily index closes (Nifty 50 and every sector index), and each stock compared with the
Nifty 50 and the sector index you chose for it (decisions V8-8/V8-F1: you set it in the Stock Names sheet,
column `sector_index`; peers are left out for now).

Index closes come from NSE's public archive (one CSV a day, back to Jan 2024; probe 20 Nov 2026) and are kept in
prices.db next to the stock prices. Nothing here sends anything anywhere else.
"""
from __future__ import annotations

import bisect
import csv
import io
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

from .bhavcopy import UA, trading_days

URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{d}.csv"
NIFTY50 = "Nifty 50"
SCHEMA = """
CREATE TABLE IF NOT EXISTS index_prices (date TEXT, name TEXT, close REAL, PRIMARY KEY (date, name));
CREATE TABLE IF NOT EXISTS index_days (date TEXT PRIMARY KEY);
"""
SECTOR_MAP = "sector_map"          # journal meta: {SYMBOL: index name}, sent by n8n from the Stock Names sheet


class Missing(Exception):
    """No file for that day (weekend, holiday, or not published yet)."""


def ensure(store):
    store.pdb.executescript(SCHEMA)


def parse(text: str) -> list[dict]:
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        name, d, close = r.get("Index Name"), r.get("Index Date"), r.get("Closing Index Value")
        try:
            day = datetime.strptime(d, "%d-%m-%Y").date().isoformat()
            rows.append({"date": day, "name": name, "close": float(close)})
        except (TypeError, ValueError):
            continue
    return [x for x in rows if x["name"]]


def download(d: date, timeout: int = 30) -> list[dict]:
    req = urllib.request.Request(URL.format(d=d.strftime("%d%m%Y")), headers={"User-Agent": UA, "Accept": "text/csv,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return parse(r.read().decode("utf-8-sig", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            raise Missing(f"{d}: HTTP {e.code}") from None
        raise


def add_day(store, rows: list[dict]) -> int:
    ensure(store)
    if not rows:
        return 0
    with store.pdb:
        store.pdb.executemany("INSERT OR REPLACE INTO index_prices VALUES (:date,:name,:close)", rows)
        store.pdb.execute("INSERT OR IGNORE INTO index_days VALUES (?)", (rows[0]["date"],))
    return len(rows)


def days(store) -> set[str]:
    ensure(store)
    return {r["date"] for r in store.pdb.execute("SELECT date FROM index_days")}


def fetch_range(store, start: date, end: date, pause: float = 0.6, log=lambda *_: None, downloader=download,
                sleep=time.sleep) -> int:
    """Download every weekday in the range not stored yet. Missing days are skipped quietly; a failure is reported
    and the rest continues. Returns the number of days stored."""
    have, got = days(store), 0
    for d in trading_days(start, end):
        if d.isoformat() in have:
            continue
        try:
            n = add_day(store, downloader(d))
            got += 1 if n else 0
            log(f"{d}: {n} indices")
        except Missing:
            pass
        except Exception as e:                            # network trouble: report and continue
            log(f"{d}: failed ({type(e).__name__})")
        sleep(pause)
    return got


def names(store) -> list[str]:
    """Index names on the latest stored day (NSE renames indices now and then: always pick from this list)."""
    ensure(store)
    r = store.pdb.execute("SELECT MAX(date) d FROM index_days").fetchone()
    if not r or not r["d"]:
        return []
    return [x["name"] for x in store.pdb.execute("SELECT name FROM index_prices WHERE date=? ORDER BY name", (r["d"],))]


def resolve(store, name: str | None) -> str | None:
    """The stored spelling of an index name (case and spaces ignored), or None when NSE has no such index."""
    if not name or not str(name).strip():
        return None
    want = " ".join(str(name).split()).lower()
    for n in names(store):
        if " ".join(n.split()).lower() == want:
            return n
    return None


def set_map(store, journal, mapping: dict[str, str]) -> dict:
    """Remember the sheet's sector_index column. Unknown names are reported, never guessed."""
    clean, unknown = {}, {}
    for sym, name in (mapping or {}).items():
        sym = str(sym or "").strip().upper()
        if not sym or not str(name or "").strip():
            continue
        r = resolve(store, name)
        if r:
            clean[sym] = r
        else:
            unknown[sym] = str(name).strip()
    journal.set_meta(SECTOR_MAP, clean)
    journal.set_meta("sector_map_unknown", unknown)
    return {"mapped": clean, "unknown": unknown}


def sector_of(journal, symbol: str) -> str | None:
    return (journal.get_meta(SECTOR_MAP) or {}).get(symbol.upper().split("-")[0]) if journal is not None else None


def index_series(store, name: str, since: str) -> tuple[list[str], list[float]]:
    ensure(store)
    rows = store.pdb.execute("SELECT date, close FROM index_prices WHERE name=? AND date>=? ORDER BY date", (name, since)).fetchall()
    return [r["date"] for r in rows], [r["close"] for r in rows]


def stock_series(store, isin: str, since: str) -> tuple[list[str], list[float]]:
    rows = store.price_rows(isin, since)
    return [r["date"] for r in rows], [r["close"] for r in rows]


def close_on(series: tuple[list[str], list[float]], day: str) -> tuple[str, float] | None:
    """The last close on or before `day`."""
    ds, cs = series
    i = bisect.bisect_right(ds, day) - 1
    return (ds[i], cs[i]) if i >= 0 and cs[i] else None


def move(series, start: str, end: str) -> float | None:
    """Change from the last close on or before `start` to the last close on or before `end`."""
    a, b = close_on(series, start), close_on(series, end)
    if not a or not b or a[0] >= b[0]:
        return None
    return b[1] / a[1] - 1


def after(series, day: str, n: int) -> tuple[float | None, str | None]:
    """Change from the last close on or before `day` to the n-th trading close after it (None until it exists)."""
    ds, cs = series
    i = bisect.bisect_right(ds, day) - 1
    if i < 0 or i + n >= len(ds) or not cs[i]:
        return None, None
    return cs[i + n] / cs[i] - 1, ds[i + n]


def compare(store, journal, symbol: str, isin: str, start: str, end: str) -> dict:
    """The stock's move from `start` to `end`, next to the Nifty 50 and its sector index (when set)."""
    since = (date.fromisoformat(start) - timedelta(days=14)).isoformat()
    sector = sector_of(journal, symbol)
    out = {"stock": move(stock_series(store, isin, since), start, end) if isin else None,
           "nifty": move(index_series(store, NIFTY50, since), start, end), "sector_name": sector, "sector": None}
    if sector:
        out["sector"] = move(index_series(store, sector, since), start, end)
    return out


def periods(today: date, since_buy: date | None) -> dict[str, tuple[str, str]]:
    """Week (7 days), month (30 days) and since the buy, each ending today (decision V8-9)."""
    end = today.isoformat()
    out = {"week": ((today - timedelta(days=7)).isoformat(), end), "month": ((today - timedelta(days=30)).isoformat(), end)}
    if since_buy:
        out["since buy"] = ((since_buy - timedelta(days=1)).isoformat(), end)
    return out


def pct(v) -> str:
    return "–" if v is None else f"{v * 100:+.1f}%"


def line(cmp: dict) -> str:
    """'+2.1% · Nifty 50 +0.4% · Nifty FMCG −0.3%' (sector left out when not set)."""
    s = f"{pct(cmp['stock'])} · Nifty 50 {pct(cmp['nifty'])}"
    if cmp.get("sector_name"):
        s += f" · {cmp['sector_name']} {pct(cmp['sector'])}"
    else:
        s += " · sector index not set"
    return s
