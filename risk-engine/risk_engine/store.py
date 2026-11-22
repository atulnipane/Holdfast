"""SQLite storage: trades (the ledger's source), stops, inputs, settings, and live data from Kite and NSE."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from . import adjust
from .models import Settings, Trade

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY,
  symbol TEXT, isin TEXT, trade_date TEXT, side TEXT, qty REAL, price REAL,
  exchange TEXT, segment TEXT, series TEXT, trade_id TEXT, order_id TEXT, exec_time TEXT, seq INTEGER,
  source TEXT DEFAULT 'console',
  UNIQUE (trade_id, order_id, isin, symbol, side, qty, price, exec_time, trade_date)
);
CREATE TABLE IF NOT EXISTS stops (trade_id TEXT PRIMARY KEY, stop REAL NOT NULL);
CREATE TABLE IF NOT EXISTS inputs (
  symbol TEXT PRIMARY KEY, price REAL, high REAL, previous_stop REAL, override REAL, extra_booked REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS session (date TEXT PRIMARY KEY, access_token TEXT NOT NULL, user_id TEXT, received_at TEXT);
CREATE TABLE IF NOT EXISTS isin_map (symbol TEXT PRIMARY KEY, isin TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS live (
  isin TEXT PRIMARY KEY, symbol TEXT, price REAL, close REAL, kite_qty REAL, kite_avg REAL, updated TEXT
);
CREATE TABLE IF NOT EXISTS gtts (
  gtt_id TEXT PRIMARY KEY, symbol TEXT, isin TEXT, type TEXT, status TEXT, triggers TEXT, sell_qty REAL,
  stop_trigger REAL, updated TEXT
);
CREATE TABLE IF NOT EXISTS thesis_stop (isin TEXT PRIMARY KEY, stop REAL NOT NULL, updated TEXT);
CREATE TABLE IF NOT EXISTS weekly_review (
  isin TEXT, week TEXT, symbol TEXT, close REAL, stop REAL, below INTEGER, below_count INTEGER, reviewed TEXT,
  PRIMARY KEY (isin, week)
);
CREATE TABLE IF NOT EXISTS sync_log (id INTEGER PRIMARY KEY, at TEXT, ok INTEGER, summary TEXT);
"""

PRICES_SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
  date TEXT, isin TEXT, symbol TEXT, series TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER,
  PRIMARY KEY (date, isin)
);
CREATE INDEX IF NOT EXISTS prices_isin_date ON prices (isin, date);
CREATE INDEX IF NOT EXISTS prices_symbol_date ON prices (symbol, date);
CREATE TABLE IF NOT EXISTS price_days (date TEXT PRIMARY KEY);
"""

PLACEHOLDER_IDS = {"", "x", "d", "-"}


class Store:
    def __init__(self, path: str | Path = "risk.db", prices_path: str | Path | None = None):
        """Account data lives in `path` (small, irreplaceable: back it up daily). NSE price history lives
        in a separate `prices.db` next to it (large, re-downloadable from NSE: back it up rarely)."""
        path = str(path)
        if prices_path is None:
            prices_path = ":memory:" if path == ":memory:" else str(Path(path).with_name("prices.db"))
        self.path, self.prices_path = path, str(prices_path)
        self.action_source = None      # optional callable returning corporate-action dicts (tests); default reads journal.db
        self._act_cache = None
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.pdb = sqlite3.connect(self.prices_path, check_same_thread=False)
        self.pdb.row_factory = sqlite3.Row
        self.pdb.executescript(PRICES_SCHEMA)
        self._migrate()

    def _migrate(self):
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(trades)")}
        if "source" not in cols:  # databases created in Phase 1
            self.db.execute("ALTER TABLE trades ADD COLUMN source TEXT DEFAULT 'console'")
            self.db.commit()
        # v0.2 kept prices inside risk.db: move them to prices.db once, then shrink risk.db
        old = self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='prices'").fetchone()
        if old and self.path != ":memory:":
            self.pdb.commit()
            self.db.execute("ATTACH DATABASE ? AS p", (self.prices_path,))
            self.db.execute("INSERT OR IGNORE INTO p.prices (date,isin,symbol,open,high,low,close) "
                            "SELECT date,isin,symbol,open,high,low,close FROM main.prices")
            self.db.execute("INSERT OR IGNORE INTO p.price_days SELECT DISTINCT date FROM main.prices")
            for t in ("prices", "latest_close", "price_days"):
                self.db.execute(f"DROP TABLE IF EXISTS main.{t}")
            self.db.commit()
            self.db.execute("DETACH DATABASE p")
            self.db.execute("VACUUM")

    # ---- corporate-action adjustment (read-time only; OFF unless settings.adjust_corporate_actions) ----
    def _read_actions(self) -> list[dict]:
        """Bonus/split rows from journal.db next to risk.db, opened read-only; [] if there is no journal yet."""
        if self.path == ":memory:":
            return []
        jp = Path(self.path).with_name("journal.db")
        if not jp.exists():
            return []
        try:
            con = sqlite3.connect(f"file:{jp}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            try:
                return [dict(r) for r in con.execute(
                    "SELECT symbol, isin, ex_date, kind, ratio_from, ratio_to FROM corporate_actions "
                    "WHERE kind IN ('bonus','split')")]
            finally:
                con.close()
        except sqlite3.Error:
            return []

    def _actions(self) -> list[dict]:
        """Share-count actions already in effect today, or [] when adjustment is off (the default)."""
        if not self.settings().adjust_corporate_actions:
            return []
        if self._act_cache is None:
            self._act_cache = list(self.action_source()) if self.action_source else self._read_actions()
        return adjust.effective(self._act_cache, date.today().isoformat())

    def _symbol_of(self, isin: str) -> str:
        r = self.pdb.execute("SELECT symbol FROM prices WHERE isin=? LIMIT 1", (isin,)).fetchone()
        return r["symbol"] if r else ""

    # ---- trades -------------------------------------------------------
    def _duplicate_of(self, t: Trade, source: str):
        """Same trade already stored? Match on Kite's trade ID first; across sources (Console vs API)
        also match on symbol/ISIN, side, quantity, price and execution minute."""
        if t.trade_id.lower() not in PLACEHOLDER_IDS:
            r = self.db.execute("SELECT id, isin FROM trades WHERE trade_id=? AND (order_id=? OR order_id='' OR ?='')",
                                (t.trade_id, t.order_id, t.order_id)).fetchone()
            if r:
                return r
        minute = t.exec_time.strftime("%Y-%m-%dT%H:%M") if t.exec_time else None
        for r in self.db.execute(
                "SELECT id, isin, symbol, exec_time, source FROM trades WHERE side=? AND qty=? AND ABS(price-?)<0.005 "
                "AND trade_date=? AND source<>?", (t.side, t.qty, t.price, t.trade_date.isoformat(), source)):
            same_inst = (t.isin and r["isin"] == t.isin) or r["symbol"] == t.symbol
            same_min = not minute or not r["exec_time"] or r["exec_time"][:16] == minute
            if same_inst and same_min:
                return r
        return None

    def add_trades(self, trades: list[Trade], source: str = "console") -> int:
        added = 0
        for t in trades:
            dup = self._duplicate_of(t, source)
            if dup:
                if t.isin and not dup["isin"]:
                    self.db.execute("UPDATE trades SET isin=? WHERE id=?", (t.isin, dup["id"]))
                continue
            cur = self.db.execute(
                "INSERT OR IGNORE INTO trades (symbol,isin,trade_date,side,qty,price,exchange,segment,series,"
                "trade_id,order_id,exec_time,seq,source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (t.symbol, t.isin, t.trade_date.isoformat(), t.side, t.qty, t.price, t.exchange, t.segment, t.series,
                 t.trade_id, t.order_id, t.exec_time.isoformat() if t.exec_time else "", t.seq, source))
            added += cur.rowcount
        self.db.commit()
        return added

    def trades(self) -> list[Trade]:
        """All trades; a blank ISIN (trades captured from the API) is filled from the symbol→ISIN map."""
        imap = self.isin_map()
        out = []
        for r in self.db.execute("SELECT * FROM trades ORDER BY id"):
            out.append(Trade(
                symbol=r["symbol"], isin=r["isin"] or imap.get(r["symbol"], ""), trade_date=date.fromisoformat(r["trade_date"]),
                side=r["side"], qty=r["qty"], price=r["price"], exchange=r["exchange"], segment=r["segment"],
                series=r["series"], trade_id=r["trade_id"], order_id=r["order_id"],
                exec_time=datetime.fromisoformat(r["exec_time"]) if r["exec_time"] else None, seq=r["id"]))
        acts = self._actions()
        if acts:
            out = [adjust.adjust_trade(t, adjust.for_stock(acts, t.isin, t.symbol)) for t in out]
        return out

    def clear_trades(self):
        self.db.execute("DELETE FROM trades"); self.db.commit()

    # ---- symbol → ISIN --------------------------------------------------
    def set_isin(self, symbol: str, isin: str):
        if symbol and isin:
            self.db.execute("INSERT INTO isin_map VALUES (?,?) ON CONFLICT(symbol) DO UPDATE SET isin=excluded.isin", (symbol, isin))

    def isin_map(self) -> dict[str, str]:
        m = {r["symbol"]: r["isin"] for r in self.db.execute("SELECT symbol, isin FROM trades WHERE isin<>''")}
        m.update({r["symbol"]: r["isin"] for r in self.db.execute("SELECT * FROM isin_map")})
        return m

    # ---- stops --------------------------------------------------------
    def set_stop(self, trade_id: str, stop: float | None):
        if stop is None:
            self.db.execute("DELETE FROM stops WHERE trade_id=?", (trade_id,))
        else:
            self.db.execute("INSERT INTO stops VALUES (?,?) ON CONFLICT(trade_id) DO UPDATE SET stop=excluded.stop", (trade_id, stop))
        self.db.commit()

    def stops(self) -> dict[str, float]:
        out = {r["trade_id"]: r["stop"] for r in self.db.execute("SELECT * FROM stops")}
        acts = self._actions()
        if acts and out:
            imap = self.isin_map()
            for r in self.db.execute("SELECT trade_id, trade_date, isin, symbol FROM trades"):
                if r["trade_id"] in out:
                    mine = adjust.for_stock(acts, r["isin"] or imap.get(r["symbol"], ""), r["symbol"])
                    out[r["trade_id"]] = adjust.adjust_stop(out[r["trade_id"]], r["trade_date"], mine)
        return out

    # ---- manual per-stock inputs ----------------------------------------
    def set_input(self, symbol: str, **values):
        cur = self.inputs().get(symbol, {})
        cur.update(values)
        self.db.execute(
            "INSERT INTO inputs (symbol,price,high,previous_stop,override,extra_booked) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(symbol) DO UPDATE SET price=excluded.price, high=excluded.high, previous_stop=excluded.previous_stop, "
            "override=excluded.override, extra_booked=excluded.extra_booked",
            (symbol, cur.get("price"), cur.get("high"), cur.get("previous_stop"), cur.get("override"), cur.get("extra_booked") or 0))
        self.db.commit()

    def inputs(self) -> dict[str, dict]:
        return {r["symbol"]: dict(r) for r in self.db.execute("SELECT * FROM inputs")}

    # ---- settings -------------------------------------------------------
    def settings(self) -> Settings:
        r = self.db.execute("SELECT data FROM settings WHERE id=1").fetchone()
        if not r:
            return Settings()
        d = json.loads(r["data"])
        d["ladder"] = [tuple(x) for x in d.get("ladder", [])] or Settings().ladder
        known = set(Settings.__dataclass_fields__)
        return Settings(**{k: v for k, v in d.items() if k in known})

    def save_settings(self, s: Settings):
        self.db.execute("INSERT INTO settings VALUES (1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (json.dumps(asdict(s)),))
        self.db.commit()

    # ---- Kite session ---------------------------------------------------
    def set_session(self, d: str, token: str, user_id: str = ""):
        self.db.execute("INSERT INTO session VALUES (?,?,?,?) ON CONFLICT(date) DO UPDATE SET access_token=excluded.access_token, "
                        "user_id=excluded.user_id, received_at=excluded.received_at", (d, token, user_id, datetime.now().isoformat()))
        self.db.commit()

    def session(self, d: str) -> dict | None:
        r = self.db.execute("SELECT * FROM session WHERE date=?", (d,)).fetchone()
        return dict(r) if r else None

    # ---- live data from Kite ---------------------------------------------
    def replace_live(self, rows: list[dict]):
        self.db.execute("DELETE FROM live")
        self.db.executemany("INSERT INTO live VALUES (:isin,:symbol,:price,:close,:kite_qty,:kite_avg,:updated)", rows)
        self.db.commit()

    def live(self) -> dict[str, dict]:
        return {r["isin"]: dict(r) for r in self.db.execute("SELECT * FROM live")}

    def replace_gtts(self, rows: list[dict]):
        self.db.execute("DELETE FROM gtts")
        self.db.executemany("INSERT INTO gtts VALUES (:gtt_id,:symbol,:isin,:type,:status,:triggers,:sell_qty,:stop_trigger,:updated)", rows)
        self.db.commit()

    def gtts(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM gtts")]

    # ---- price history (bhavcopy), in prices.db --------------------------------
    # The full NSE equity universe is kept (all series EQ/BE/…, with volume) for future backtesting.
    SPLIT_DROP = 0.60   # a close below 60% of the previous one is treated as a split/bonus

    def add_price_day(self, d: str, rows: list[dict], replace: bool = False) -> tuple[int, int]:
        """Store one day's prices, keeping only the series in settings (default EQ, BE, BZ).
        With `replace`, the day's existing rows are removed first (used to refill old days).
        Returns (rows kept, rows dropped)."""
        keep = {x.upper() for x in self.settings().price_series}
        kept = [{"series": None, "volume": None, **r} for r in rows if (r.get("series") or "").upper() in keep]
        if not kept:                                                    # P3: a file without usable rows is not a stored day
            return 0, len(rows)
        with self.pdb:
            if replace:
                self.pdb.execute("DELETE FROM prices WHERE date=?", (d,))
            self.pdb.executemany(
                "INSERT OR REPLACE INTO prices VALUES (:date,:isin,:symbol,:series,:open,:high,:low,:close,:volume)", kept)
            self.pdb.execute("INSERT OR IGNORE INTO price_days VALUES (?)", (d,))
        return len(kept), len(rows) - len(kept)

    def days_needing_refill(self) -> list[str]:
        """Days stored without series or volume (history downloaded with v0.2)."""
        return [r["date"] for r in self.pdb.execute(
            "SELECT DISTINCT date FROM prices WHERE series IS NULL OR volume IS NULL ORDER BY date")]

    def add_prices(self, rows: list[dict]):
        by_day: dict[str, list] = {}
        for r in rows:
            by_day.setdefault(r["date"], []).append(r)
        for d in sorted(by_day):
            self.add_price_day(d, by_day[d])

    def price_dates(self) -> set[str]:
        return {r["date"] for r in self.pdb.execute("SELECT date FROM price_days")}

    def last_close(self, symbol: str) -> tuple[float, str] | None:
        r = self.pdb.execute("SELECT close, date FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", (symbol,)).fetchone()
        return (r["close"], r["date"]) if r else None

    def peak_since(self, isin: str, since: str) -> tuple[float | None, str]:
        """Highest close since `since`. Prices are not adjusted for splits/bonuses, so if the close
        ever fell below 60% of the day before, only closes after that day count (and a note says so)."""
        rows = self.pdb.execute("SELECT date, close FROM prices WHERE isin=? AND date>=? ORDER BY date", (isin, since)).fetchall()
        acts = self._actions()
        if acts and rows:
            rows = adjust.adjust_rows([dict(r) for r in rows], adjust.for_stock(acts, isin, self._symbol_of(isin)))
        if not rows:
            return None, ""
        start, note = 0, ""
        for i in range(1, len(rows)):
            if rows[i - 1]["close"] and rows[i]["close"] < self.SPLIT_DROP * rows[i - 1]["close"]:
                start, note = i, f"Possible split/bonus on {rows[i]['date']}: peak measured from then"
        return max(r["close"] for r in rows[start:]), note

    def price_rows(self, isin: str, since: str) -> list[dict]:
        rows = [dict(r) for r in self.pdb.execute(
            "SELECT date, open, high, low, close FROM prices WHERE isin=? AND date>=? ORDER BY date", (isin, since))]
        acts = self._actions()
        return adjust.adjust_rows(rows, adjust.for_stock(acts, isin, self._symbol_of(isin))) if acts and rows else rows

    def highest_close(self, isin: str, since: str) -> float | None:
        return self.peak_since(isin, since)[0]

    def price_stats(self) -> dict:
        r = self.pdb.execute("SELECT COUNT(*) n, COUNT(DISTINCT isin) s, MIN(date) a, MAX(date) b FROM prices").fetchone()
        series = {(x["series"] or "missing"): x["n"] for x in self.pdb.execute(
            "SELECT series, COUNT(*) n FROM prices GROUP BY series ORDER BY n DESC")}
        return {"rows": r["n"], "stocks": r["s"], "from": r["a"], "to": r["b"], "days": len(self.price_dates()),
                "by_series": series, "days_needing_refill": len(self.days_needing_refill())}

    def backup_to(self, dest: str, prices_dest: str | None = None):
        """Consistent copies (safe while the engine runs). risk.db always; prices.db only if asked."""
        for src, target_path in ((self.db, dest), (self.pdb, prices_dest)):
            if not target_path:
                continue
            src.commit()
            target = sqlite3.connect(target_path)
            with target:
                src.backup(target)
            target.close()

    # ---- thesis stop memory (stops never move down) ----------------------------
    def thesis(self) -> dict[str, float]:
        acts = self._actions()
        if not acts:
            return {r["isin"]: r["stop"] for r in self.db.execute("SELECT * FROM thesis_stop")}
        sym = {v: k for k, v in self.isin_map().items()}
        return {r["isin"]: adjust.adjust_thesis(r["stop"], r["updated"], adjust.for_stock(acts, r["isin"], sym.get(r["isin"], "")))
                for r in self.db.execute("SELECT * FROM thesis_stop")}

    def set_thesis(self, isin: str, stop: float | None):
        if stop is None:
            self.db.execute("DELETE FROM thesis_stop WHERE isin=?", (isin,))
        else:
            self.db.execute("INSERT INTO thesis_stop VALUES (?,?,?) ON CONFLICT(isin) DO UPDATE SET stop=excluded.stop, "
                            "updated=excluded.updated", (isin, stop, datetime.now().isoformat(timespec="seconds")))
        self.db.commit()

    # ---- weekly review state ------------------------------------------------
    def save_review(self, row: dict):
        self.db.execute("INSERT INTO weekly_review VALUES (:isin,:week,:symbol,:close,:stop,:below,:below_count,:reviewed) "
                        "ON CONFLICT(isin, week) DO UPDATE SET close=excluded.close, stop=excluded.stop, below=excluded.below, "
                        "below_count=excluded.below_count, reviewed=excluded.reviewed", row)
        self.db.commit()

    def last_review(self, isin: str, before_week: str | None = None) -> dict | None:
        q, a = "SELECT * FROM weekly_review WHERE isin=?", [isin]
        if before_week:
            q += " AND week<?"; a.append(before_week)
        r = self.db.execute(q + " ORDER BY week DESC LIMIT 1", a).fetchone()
        return dict(r) if r else None

    def log_sync(self, ok: bool, summary: dict):
        self.db.execute("INSERT INTO sync_log (at, ok, summary) VALUES (?,?,?)", (datetime.now().isoformat(), int(ok), json.dumps(summary, default=str)))
        self.db.commit()
