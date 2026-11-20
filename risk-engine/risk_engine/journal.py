"""journal.db: everything Stage 6 captures that can't be recalculated later.

Messages sent to you, articles used by research, daily risk snapshots, your trade reasons, exchange filings,
results, the calendar, corporate actions, ownership disclosures, source documents, and full analyses.
Irreplaceable: backed up daily. Kept separate from risk.db (account data) and prices.db (rebuildable).
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, sent_at TEXT NOT NULL, workflow TEXT, kind TEXT, symbols TEXT, text TEXT NOT NULL,
  telegram_id TEXT, source TEXT DEFAULT 'live', fingerprint TEXT UNIQUE, html TEXT
);
CREATE INDEX IF NOT EXISTS messages_time ON messages (sent_at);
CREATE TABLE IF NOT EXISTS message_symbols (message_id INTEGER, symbol TEXT, PRIMARY KEY (message_id, symbol));
CREATE INDEX IF NOT EXISTS message_symbols_sym ON message_symbols (symbol);

CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY, symbol TEXT, isin TEXT, url TEXT NOT NULL, title TEXT, site TEXT, published TEXT,
  fetched_at TEXT, text TEXT, summary TEXT, model TEXT, mode TEXT, run_id TEXT, fetch_status TEXT DEFAULT 'pending',
  fetch_note TEXT, attempts INTEGER DEFAULT 0, words INTEGER, downloaded_at TEXT, UNIQUE (url, symbol)
);
CREATE INDEX IF NOT EXISTS articles_sym ON articles (symbol, published);

CREATE TABLE IF NOT EXISTS snapshots (
  date TEXT, isin TEXT, symbol TEXT, qty REAL, avg REAL, price REAL, current_r REAL, thesis REAL, thesis_source TEXT,
  gtt_triggers TEXT, breakeven_status TEXT, risk_pct REAL, heat_pct REAL, taken_at TEXT, final INTEGER DEFAULT 1,
  PRIMARY KEY (date, isin)
);

CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY, created_at TEXT, symbol TEXT, isin TEXT, trade_id TEXT, kind TEXT, text TEXT, order_ref TEXT
);
CREATE TABLE IF NOT EXISTS order_refs (
  ref TEXT PRIMARY KEY, seq INTEGER UNIQUE, order_key TEXT UNIQUE, symbol TEXT, side TEXT, first_date TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS decisions_sym ON decisions (symbol, created_at);

CREATE TABLE IF NOT EXISTS filings (
  id TEXT PRIMARY KEY, symbol TEXT, isin TEXT, exchange TEXT, category TEXT, cls TEXT, subject TEXT, summary TEXT,
  nse_summary TEXT, filed_at TEXT, pdf_url TEXT, xbrl_url TEXT, material INTEGER DEFAULT 0, ai_summary TEXT,
  notified_at TEXT
);
CREATE INDEX IF NOT EXISTS filings_sym ON filings (symbol, filed_at);

CREATE TABLE IF NOT EXISTS results (
  symbol TEXT, isin TEXT, period_end TEXT, period_start TEXT, basis TEXT, audited TEXT, revenue REAL,
  other_income REAL, total_income REAL, expenses REAL, material_cost REAL, employee_cost REAL, finance_cost REAL,
  depreciation REAL, exceptional REAL, pbt REAL, tax REAL, net_profit REAL, eps REAL, ebitda REAL, filed_at TEXT,
  xbrl_url TEXT, source TEXT, PRIMARY KEY (symbol, period_end, basis)
);

CREATE TABLE IF NOT EXISTS calendar (
  symbol TEXT, date TEXT, kind TEXT, purpose TEXT, detail TEXT, source TEXT, PRIMARY KEY (symbol, date, kind)
);

CREATE TABLE IF NOT EXISTS corporate_actions (
  symbol TEXT, isin TEXT, ex_date TEXT, record_date TEXT, kind TEXT, subject TEXT, ratio_from REAL, ratio_to REAL,
  amount REAL, PRIMARY KEY (symbol, ex_date, subject)
);

CREATE TABLE IF NOT EXISTS ownership (
  id TEXT PRIMARY KEY, symbol TEXT, kind TEXT, person TEXT, category TEXT, action TEXT, quantity REAL, value REAL,
  pct_before REAL, pct_after REAL, date_from TEXT, date_to TEXT, filed_at TEXT, mode TEXT, url TEXT, flag TEXT
);
CREATE INDEX IF NOT EXISTS ownership_sym ON ownership (symbol, filed_at);

CREATE TABLE IF NOT EXISTS documents (
  url TEXT PRIMARY KEY, symbol TEXT, kind TEXT, filing_id TEXT, pages INTEGER, words INTEGER, readable INTEGER,
  text TEXT, fetched_at TEXT
);

CREATE TABLE IF NOT EXISTS analyses (
  id TEXT PRIMARY KEY, seq INTEGER UNIQUE, kind TEXT, symbol TEXT, period TEXT, created_at TEXT, model TEXT,
  prompt_version TEXT, inputs TEXT, title TEXT, body_md TEXT, data_json TEXT, summary_text TEXT, file_path TEXT,
  superseded_by TEXT
);
CREATE INDEX IF NOT EXISTS analyses_sym ON analyses (symbol, created_at);

CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

IST = timezone(timedelta(hours=5, minutes=30))


def ist_now() -> datetime:
    """Indian time without a zone, whatever the container's clock is set to (Docker images default to UTC).
    Every journal timestamp uses it, so live logs, the Telegram import (Indian times) and n8n agree."""
    return datetime.now(IST).replace(tzinfo=None)


now = lambda: ist_now().isoformat(timespec="seconds")


class Journal:
    def __init__(self, path: str | Path, reports_dir: str | Path | None = None, timeout: float = 30.0):
        """`timeout`: seconds a write waits for another writer to finish before "database is locked"
        (setting journal_busy_seconds; SQLite's own default is 5)."""
        self.path = str(path)
        self.db = sqlite3.connect(self.path, check_same_thread=False, timeout=timeout)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._migrate()
        if reports_dir is None:
            reports_dir = None if self.path == ":memory:" else Path(self.path).with_name("reports")
        self.reports_dir = Path(reports_dir) if reports_dir else None

    def close(self):
        """Close the connection now. Python only frees an unused SQLite connection at its next garbage collection,
        which can take hours on a quiet server; any write left open on it keeps journal.db locked (DF-3, 20 Nov)."""
        try:
            self.db.close()
        except sqlite3.Error:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    MIGRATIONS = {"messages": {"html": "TEXT"}, "decisions": {"order_ref": "TEXT"},
                  "snapshots": {"taken_at": "TEXT", "final": "INTEGER DEFAULT 1"},
                  "ownership": {"notified_at": "TEXT"}, "results": {"notified_at": "TEXT"}, "analyses": {"notified_at": "TEXT"},
                  "articles": {"fetch_status": "TEXT DEFAULT 'pending'", "fetch_note": "TEXT", "attempts": "INTEGER DEFAULT 0",
                               "words": "INTEGER", "downloaded_at": "TEXT"}}

    def _migrate(self):
        """Add columns introduced after a journal was first created (journals from earlier test builds)."""
        for table, cols in self.MIGRATIONS.items():
            have = {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}
            for c, decl in cols.items():
                if c not in have:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {c} {decl}")
        self.db.commit()

    # ---------- messages ----------
    def add_message(self, text: str, sent_at: str | None = None, workflow: str = "", kind: str = "",
                    symbols: list[str] | None = None, telegram_id: str | None = None, source: str = "live",
                    html: str | None = None) -> int | None:
        """Store one message. Duplicates (same Telegram ID, or same text at the same minute) are skipped."""
        sent_at = sent_at or now()
        fp = ("tg:" + str(telegram_id)) if telegram_id else \
            "h:" + hashlib.sha1((sent_at[:16] + "|" + text).encode()).hexdigest()
        cur = self.db.execute(
            "INSERT OR IGNORE INTO messages (sent_at, workflow, kind, symbols, text, telegram_id, source, fingerprint, html) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (sent_at, workflow, kind, json.dumps(sorted(set(symbols or []))), text, telegram_id, source, fp, html))
        if not cur.rowcount:
            self.db.commit()           # a skipped duplicate still opened a write: end it, or journal.db stays locked (DF-3)
            return None
        mid = cur.lastrowid
        self.db.executemany("INSERT OR IGNORE INTO message_symbols VALUES (?,?)", [(mid, s) for s in set(symbols or [])])
        self.db.commit()
        return mid

    def messages(self, symbol: str | None = None, since: str | None = None, until: str | None = None,
                 kind: str | None = None, limit: int = 500) -> list[dict]:
        q, a = "SELECT m.* FROM messages m", []
        where = []
        if symbol:
            q += " JOIN message_symbols s ON s.message_id = m.id"
            where.append("s.symbol = ?"); a.append(symbol)
        if since:
            where.append("m.sent_at >= ?"); a.append(since)
        if until:
            where.append("m.sent_at <= ?"); a.append(until)
        if kind:
            where.append("m.kind = ?"); a.append(kind)
        if where:
            q += " WHERE " + " AND ".join(where)
        q += " ORDER BY m.sent_at DESC LIMIT ?"; a.append(limit)
        return [dict(r) for r in self.db.execute(q, a)]

    # ---------- articles ----------
    def add_articles(self, rows: list[dict]) -> int:
        n = 0
        for r in rows:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO articles (symbol, isin, url, title, site, published, fetched_at, text, summary, model, mode, run_id) "
                "VALUES (:symbol,:isin,:url,:title,:site,:published,:fetched_at,:text,:summary,:model,:mode,:run_id)",
                {"symbol": "", "isin": "", "title": "", "site": "", "published": None, "fetched_at": now(), "text": "",
                 "summary": "", "model": "", "mode": "", "run_id": "", **r})
            n += cur.rowcount
        self.db.commit()
        return n

    def articles_to_download(self, max_attempts: int, limit: int = 50) -> list[dict]:
        """Articles not downloaded yet, or that failed for a temporary reason and have attempts left. Oldest first."""
        return [dict(r) for r in self.db.execute(
            "SELECT * FROM articles WHERE fetch_status IS NULL OR fetch_status='pending' "
            "OR (fetch_status='failed' AND COALESCE(attempts,0) < ?) ORDER BY id LIMIT ?", (max_attempts, limit))]

    def set_article_download(self, article_id: int, status: str, note: str = "", text: str | None = None,
                             extra: dict | None = None):
        """Record a download attempt. Text is only written when the download produced some."""
        sets = {"fetch_status": status, "fetch_note": note[:300], "downloaded_at": now()}
        if text is not None:
            sets.update(text=text, words=len(text.split()))
        for k, v in (extra or {}).items():               # title, site, published found on the page fill blanks only
            if k in ("title", "site", "published") and v:
                self.db.execute(f"UPDATE articles SET {k}=? WHERE id=? AND ({k} IS NULL OR {k}='')", (v, article_id))
        cols = ", ".join(f"{k}=?" for k in sets)
        self.db.execute(f"UPDATE articles SET {cols}, attempts=COALESCE(attempts,0)+1 WHERE id=?", (*sets.values(), article_id))
        self.db.commit()

    def article_status_counts(self) -> dict:
        return {r["s"] or "pending": r["n"] for r in self.db.execute(
            "SELECT fetch_status s, COUNT(*) n FROM articles GROUP BY fetch_status")}

    def articles(self, symbol: str, since: str | None = None, limit: int = 100) -> list[dict]:
        q, a = "SELECT * FROM articles WHERE symbol = ?", [symbol]
        if since:
            q += " AND COALESCE(published, fetched_at) >= ?"; a.append(since)
        return [dict(r) for r in self.db.execute(q + " ORDER BY COALESCE(published, fetched_at) DESC LIMIT ?", a + [limit])]

    # ---------- snapshots ----------
    def add_snapshots(self, rows: list[dict], taken_at: str | None = None, final: bool = True) -> int:
        """Store a day's snapshot (decisions 6A-9, O-2). A run before the cutoff (4:15 PM) is *provisional*; the first
        run at or after the cutoff is *final*. A final snapshot is never replaced; a provisional one is replaced by any
        later run, provisional or final. Returns the rows stored (0 when the day's final snapshot already exists)."""
        if not rows:
            return 0
        day = rows[0]["date"]
        if self.db.execute("SELECT 1 FROM snapshots WHERE date=? AND COALESCE(final,1)=1 LIMIT 1", (day,)).fetchone():
            return 0
        self.db.execute("DELETE FROM snapshots WHERE date=?", (day,))           # a provisional snapshot gives way
        stamp = taken_at or now()
        self.db.executemany(
            "INSERT INTO snapshots (date, isin, symbol, qty, avg, price, current_r, thesis, thesis_source, gtt_triggers, "
            "breakeven_status, risk_pct, heat_pct, taken_at, final) VALUES (:date,:isin,:symbol,:qty,:avg,:price,"
            ":current_r,:thesis,:thesis_source,:gtt_triggers,:breakeven_status,:risk_pct,:heat_pct,:taken_at,:final)",
            [{**r, "taken_at": stamp, "final": int(final)} for r in rows])
        self.db.commit()
        return len(rows)

    def snapshots(self, date: str | None = None, isin: str | None = None) -> list[dict]:
        q, a, w = "SELECT * FROM snapshots", [], []
        if date:
            w.append("date = ?"); a.append(date)
        if isin:
            w.append("isin = ?"); a.append(isin)
        return [dict(r) for r in self.db.execute(q + (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY date", a)]

    # ---------- decisions ----------
    def add_decision(self, symbol: str, text: str, kind: str = "buy", isin: str = "", trade_id: str = "",
                     order_ref: str = "", created_at: str | None = None) -> int:
        cur = self.db.execute("INSERT INTO decisions (created_at, symbol, isin, trade_id, kind, text, order_ref) "
                              "VALUES (?,?,?,?,?,?,?)", (created_at or now(), symbol, isin, trade_id, kind, text, order_ref))
        self.db.commit()
        return cur.lastrowid

    # ---------- order references (T1, T2, ...): one per order, never reused (decisions O-1, 6A-11e) ----------
    def order_ref(self, order_key: str, symbol: str, side: str, first_date: str) -> str:
        r = self.db.execute("SELECT ref FROM order_refs WHERE order_key=?", (order_key,)).fetchone()
        if r:
            return r["ref"]
        seq = (self.db.execute("SELECT MAX(seq) m FROM order_refs").fetchone()["m"] or 0) + 1
        ref = f"T{seq}"
        self.db.execute("INSERT INTO order_refs VALUES (?,?,?,?,?,?,?)", (ref, seq, order_key, symbol, side, first_date, now()))
        self.db.commit()
        return ref

    def order_by_ref(self, ref: str) -> dict | None:
        r = self.db.execute("SELECT * FROM order_refs WHERE ref=?", (ref.upper(),)).fetchone()
        return dict(r) if r else None

    def reason_for_ref(self, ref: str) -> dict | None:
        r = self.db.execute("SELECT * FROM decisions WHERE order_ref=? ORDER BY created_at LIMIT 1", (ref.upper(),)).fetchone()
        return dict(r) if r else None

    def decisions(self, symbol: str | None = None) -> list[dict]:
        q, a = "SELECT * FROM decisions", []
        if symbol:
            q += " WHERE symbol = ?"; a.append(symbol)
        return [dict(r) for r in self.db.execute(q + " ORDER BY created_at DESC", a)]

    def trades_with_reason(self) -> set[str]:
        return {r["trade_id"] for r in self.db.execute("SELECT trade_id FROM decisions WHERE trade_id <> ''")}

    # ---------- filings, results, calendar, actions, ownership ----------
    def upsert(self, table: str, rows: list[dict], keep: tuple = ()) -> int:
        """Insert rows; on conflict update every column except those in `keep` (e.g. ai_summary, notified_at)."""
        if not rows:
            return 0
        cols = list(rows[0].keys())
        upd = ", ".join(f"{c}=excluded.{c}" for c in cols if c not in keep)
        pk = {"filings": "id", "ownership": "id", "documents": "url", "results": "symbol, period_end, basis",
              "calendar": "symbol, date, kind", "corporate_actions": "symbol, ex_date, subject"}[table]
        before = self.db.total_changes
        self.db.executemany(
            f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)}) "
            f"ON CONFLICT({pk}) DO UPDATE SET {upd}", rows)
        self.db.commit()
        return self.db.total_changes - before

    def new_filing_ids(self, ids: list[str]) -> set[str]:
        if not ids:
            return set()
        have = {r["id"] for r in self.db.execute(f"SELECT id FROM filings WHERE id IN ({','.join('?' * len(ids))})", ids)}
        return set(ids) - have

    def filings(self, symbol: str | None = None, since: str | None = None, cls: str | None = None,
                unnotified: bool = False, limit: int = 200) -> list[dict]:
        q, a, w = "SELECT * FROM filings", [], []
        for cond, val in (("symbol = ?", symbol), ("filed_at >= ?", since), ("cls = ?", cls)):
            if val:
                w.append(cond); a.append(val)
        if unnotified:
            w.append("notified_at IS NULL")
        return [dict(r) for r in self.db.execute(
            q + (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY filed_at DESC LIMIT ?", a + [limit])]

    def mark_notified(self, ids: list[str]):
        self.db.executemany("UPDATE filings SET notified_at=? WHERE id=?", [(now(), i) for i in ids])
        self.db.commit()

    # ---------- announced once: ownership changes and results (filings use notified_at the same way) ----------
    def unnotified(self, table: str, symbols: list[str] | None = None) -> list[dict]:
        assert table in ("ownership", "results", "filings")
        q, a = f"SELECT * FROM {table} WHERE notified_at IS NULL", []
        if symbols is not None:
            if not symbols:
                return []
            q += f" AND symbol IN ({','.join('?' * len(symbols))})"; a += list(symbols)
        order = "filed_at" if table != "results" else "period_end"
        return [dict(r) for r in self.db.execute(q + f" ORDER BY {order}", a)]

    def mark_ownership_notified(self, ids: list[str]):
        self.db.executemany("UPDATE ownership SET notified_at=? WHERE id=?", [(now(), i) for i in ids])
        self.db.commit()

    def mark_results_notified(self, keys: list[tuple[str, str, str]]):
        self.db.executemany("UPDATE results SET notified_at=? WHERE symbol=? AND period_end=? AND basis=?",
                            [(now(), *k) for k in keys])
        self.db.commit()

    def mark_symbol_seen(self, symbol: str):
        """A stock's first fetch is history, not news: its ownership rows and results are marked announced."""
        self.db.execute("UPDATE ownership SET notified_at=? WHERE symbol=? AND notified_at IS NULL", (now(), symbol))
        self.db.execute("UPDATE results SET notified_at=? WHERE symbol=? AND notified_at IS NULL", (now(), symbol))
        self.db.commit()

    def results(self, symbol: str, basis: str | None = None, limit: int = 8) -> list[dict]:
        q, a = "SELECT * FROM results WHERE symbol = ?", [symbol]
        if basis:
            q += " AND basis = ?"; a.append(basis)
        return [dict(r) for r in self.db.execute(q + " ORDER BY period_end DESC LIMIT ?", a + [limit])]

    def calendar(self, since: str, until: str, symbols: list[str] | None = None) -> list[dict]:
        q, a = "SELECT * FROM calendar WHERE date BETWEEN ? AND ?", [since, until]
        if symbols:
            q += f" AND symbol IN ({','.join('?' * len(symbols))})"; a += symbols
        return [dict(r) for r in self.db.execute(q + " ORDER BY date, symbol", a)]

    def corporate_actions(self, symbol: str | None = None) -> list[dict]:
        q, a = "SELECT * FROM corporate_actions", []
        if symbol:
            q += " WHERE symbol = ?"; a.append(symbol)
        return [dict(r) for r in self.db.execute(q + " ORDER BY ex_date", a)]

    def ownership(self, symbol: str | None = None, since: str | None = None) -> list[dict]:
        q, a, w = "SELECT * FROM ownership", [], []
        if symbol:
            w.append("symbol = ?"); a.append(symbol)
        if since:
            w.append("filed_at >= ?"); a.append(since)
        return [dict(r) for r in self.db.execute(q + (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY filed_at DESC", a)]

    # ---------- documents ----------
    def add_document(self, url: str, symbol: str, kind: str, text: str, pages: int, filing_id: str = "") -> None:
        words = len(text.split())
        self.upsert("documents", [{"url": url, "symbol": symbol, "kind": kind, "filing_id": filing_id, "pages": pages,
                                   "words": words, "readable": int(words >= 30 * max(pages, 1)), "text": text,
                                   "fetched_at": now()}])

    def document(self, url: str) -> dict | None:
        r = self.db.execute("SELECT * FROM documents WHERE url = ?", (url,)).fetchone()
        return dict(r) if r else None

    # ---------- analyses: full version stored once, rendered per channel ----------
    def add_analysis(self, kind: str, symbol: str, title: str, body_md: str, data: dict, summary_text: str,
                     model: str = "", prompt_version: str = "", inputs: list | None = None, period: str = "",
                     supersedes: str | None = None) -> str:
        seq = (self.db.execute("SELECT MAX(seq) m FROM analyses").fetchone()["m"] or 0) + 1
        aid = f"A{seq}"
        created = now()
        path = self._write_report(aid, kind, symbol, created, title, body_md)
        self.db.execute(
            "INSERT INTO analyses (id, seq, kind, symbol, period, created_at, model, prompt_version, inputs, title, "
            "body_md, data_json, summary_text, file_path) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, seq, kind, symbol, period, created, model, prompt_version, json.dumps(inputs or []), title,
             body_md, json.dumps(data, default=str), summary_text, path))
        if supersedes:
            self.db.execute("UPDATE analyses SET superseded_by=? WHERE id=?", (aid, supersedes))
        self.db.commit()
        return aid

    def _write_report(self, aid, kind, symbol, created, title, body_md) -> str:
        if not self.reports_dir:
            return ""
        d = self.reports_dir / created[:4] / created[5:7]
        d.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in (symbol or "portfolio"))
        p = d / f"{created[:10]}_{kind}_{safe}_{aid}.md"
        p.write_text(f"# {title}\n\n{body_md.strip()}\n\n---\n*{aid} · {kind} · {created}*\n", encoding="utf-8")
        return str(p)

    def analysis(self, aid: str) -> dict | None:
        r = self.db.execute("SELECT * FROM analyses WHERE id = ?", (aid.upper(),)).fetchone()
        return dict(r) if r else None

    def analyses(self, symbol: str | None = None, kind: str | None = None, current_only: bool = True,
                 limit: int = 20) -> list[dict]:
        q, a, w = "SELECT id, kind, symbol, period, created_at, title, summary_text, file_path FROM analyses", [], []
        if symbol:
            w.append("symbol = ?"); a.append(symbol)
        if kind:
            w.append("kind = ?"); a.append(kind)
        if current_only:
            w.append("superseded_by IS NULL")
        return [dict(r) for r in self.db.execute(
            q + (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY seq DESC LIMIT ?", a + [limit])]

    # ---------- meta, stats, backup ----------
    def get_meta(self, key: str, default=None):
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(r["value"]) if r else default

    def set_meta(self, key: str, value):
        self.db.execute("INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, json.dumps(value, default=str)))
        self.db.commit()

    def stats(self) -> dict:
        out = {}
        for t in ("messages", "articles", "snapshots", "decisions", "filings", "results", "calendar",
                  "corporate_actions", "ownership", "documents", "analyses"):
            out[t] = self.db.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
        r = self.db.execute("SELECT MIN(sent_at) a, MAX(sent_at) b FROM messages").fetchone()
        out["messages_from"], out["messages_to"] = r["a"], r["b"]
        if self.path != ":memory:" and os.path.exists(self.path):
            out["size_mb"] = round(os.path.getsize(self.path) / 1e6, 2)
        return out

    def backup_to(self, dest: str):
        self.db.commit()
        target = sqlite3.connect(dest)
        with target:
            self.db.backup(target)
        target.close()
