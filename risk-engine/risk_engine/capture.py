"""Stage 6A capture: what can't be recalculated later is written to journal.db as it happens.

Messages sent to you, articles research used, daily risk snapshots, and your reasons (/why).
Capture must never get in the way of the stop check: callers wrap these helpers, and nothing here changes stops,
alerts or GTTs.
"""
from __future__ import annotations

import html
import json
import logging
import re
import threading
import time
import traceback
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from .journal import Journal, ist_now
from .telegram_import import SKIP_KINDS, _clean, classify, find_symbols

log = logging.getLogger("risk_engine.capture")

esc = lambda x: html.escape(str(x), quote=False)


# ---------------- journal access ----------------

def journal_for(store, create: bool = True) -> Journal | None:
    """journal.db next to risk.db (cached on the store). With create=False a missing journal gives None,
    so a read-only command never creates files."""
    j = getattr(store, "_journal", None)
    if j is not None:
        return j
    if store.path == ":memory:":
        j = Journal(":memory:")
    else:
        p = Path(store.path).with_name("journal.db")
        if not create and not p.exists():
            return None
        j = Journal(p, timeout=store.settings().journal_busy_seconds)
    store._journal = j
    return j


def known_symbols(store, extra=(), journal: Journal | None = None) -> set[str]:
    """Stock symbols the engine knows: traded or held, plus (with a journal) every symbol seen in filings, articles
    and the calendar, so messages about watchlist stocks are tagged too. With and without a -BE style suffix."""
    s = set(store.isin_map()) | {t.symbol for t in store.trades()} | {x.upper() for x in extra}
    if journal is not None:
        for table in ("filings", "articles", "calendar"):
            s |= {r[0] for r in journal.db.execute(f"SELECT DISTINCT symbol FROM {table} WHERE symbol IS NOT NULL")}
    return s | {x.split("-")[0] for x in s}


# ---------------- messages ----------------

def clean_text(text: str) -> str:
    """Telegram HTML to the plain text that is stored, so a message logged twice is recognised as one.
    Links keep their heading and address: 'heading (address)' (decision 6A-3)."""
    return _clean(text or "")


def log_message(journal: Journal, text: str, workflow: str = "", kind: str | None = None,
                symbols: list[str] | None = None, known: set[str] | None = None, sent_at: str | None = None,
                telegram_id: str | None = None, source: str = "live", from_user: bool = False,
                dedupe_minutes: int = 2) -> int | None:
    """Store one message. `from_user`: something you typed (kind 'command' for /commands, 'you' otherwise).
    Skipped: blank messages; login, acknowledgement, help and usage messages (decision 6A-1); the same text seen again
    within `dedupe_minutes` (the engine and n8n both logging one send). The original HTML is kept when it has links.
    Returns the new row ID, or None when nothing was stored."""
    clean = clean_text(text)
    if not clean:
        return None
    if from_user:
        k, wf = ("command" if clean.startswith("/") else "you"), "you"
    else:
        k, wf = classify(clean)
    kind = kind or k
    if not from_user and kind in SKIP_KINDS:
        return None
    if symbols is None:
        symbols = find_symbols(clean, known or set())
    if not sent_at and not telegram_id:
        since = (ist_now() - timedelta(minutes=dedupe_minutes)).isoformat(timespec="seconds")
        if journal.db.execute("SELECT 1 FROM messages WHERE text=? AND sent_at>=? LIMIT 1", (clean, since)).fetchone():
            return None
    raw = text if text and "<a " in text.lower() else None
    return journal.add_message(clean, sent_at, workflow or wf, kind, symbols, telegram_id, source, html=raw)


# ---------------- failed journal writes: saved with their exact error, replayable (decision B2) ----------------

def failure_folder(path: str | Path | None) -> Path | None:
    """Failed writes live in a 'failed' folder next to the given database (none for in-memory databases)."""
    if not path or str(path) == ":memory:":
        return None
    return Path(path).with_name("failed")


def save_failure(folder: Path | None, what: str, payload: dict, e: Exception) -> str | None:
    """Append the full payload and the exact error (type, message, traceback) to failed/journal-failures.jsonl, so the
    write can be replayed later (`journal-replay`) and the error debugged. Never raises. Returns the entry ID."""
    fid = uuid.uuid4().hex[:12]
    entry = {"id": fid, "at": now_ist().isoformat(timespec="seconds"), "what": what, "error_type": type(e).__name__,
             "error": str(e), "traceback": "".join(traceback.format_exception(type(e), e, e.__traceback__)),
             "payload": payload, "attempts": 1}
    log.error("journal write failed (%s, saved as %s): %s: %s", what, fid, type(e).__name__, e)
    if folder is None:
        return None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with _failures_file_lock, open(folder / "journal-failures.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        return fid
    except OSError as e2:
        log.error("could not save the failed write either: %s", e2)
        return None


_failures_file_lock = threading.Lock()     # appends and the replay's rewrite of journal-failures.jsonl, in one process


def read_failures(folder: Path) -> list[dict]:
    p = folder / "journal-failures.jsonl"
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def replay_one(store, journal: Journal, payload: dict) -> None:
    """Apply one saved write again. Raises if it fails again."""
    kind = payload.get("kind")
    if kind == "message":
        log_message(journal, payload["text"], payload.get("workflow", ""), payload.get("msg_kind"), payload.get("symbols"),
                    known=known_symbols(store, journal=journal), sent_at=payload.get("sent_at"),
                    telegram_id=payload.get("telegram_id"), from_user=payload.get("from_user", False))
    elif kind == "articles":
        add_articles(journal, payload["articles"])
    elif kind == "decision":
        r = add_reason(store, journal, payload["symbol"], payload["text"], payload.get("side", "buy"))
        if not r.get("ok") and "already has a reason" not in r.get("message", ""):
            raise ValueError(re.sub(r"<[^>]+>", "", r.get("message", "")))
    elif kind == "snapshot":
        journal.add_snapshots(payload["rows"], taken_at=payload.get("taken_at"), final=payload.get("final", True))
    else:
        raise ValueError(f"unknown payload kind {kind!r}")


def replay_failures(store, journal: Journal, folder: Path, budget_seconds: float | None = None,
                    clock: Callable[[], float] = time.monotonic) -> dict:
    """Retry every saved write. Successes are removed from the file; failures stay, with the new error.
    `budget_seconds`: stop trying once this much time has passed; the rest stay as they are, for the next replay.
    Writes saved while the replay runs are kept (the file is re-read before it is rewritten)."""
    entries = read_failures(folder)
    done, kept = 0, []
    start = clock()
    for e in entries:
        if budget_seconds is not None and clock() - start > budget_seconds:
            kept.append(e)
            continue
        try:
            replay_one(store, journal, e["payload"])
            done += 1
        except Exception as x:
            e.update(attempts=e.get("attempts", 1) + 1, error_type=type(x).__name__, error=str(x),
                     traceback="".join(traceback.format_exception(type(x), x, x.__traceback__)),
                     last_try=now_ist().isoformat(timespec="seconds"))
            kept.append(e)
    still = len(kept)
    if entries:
        with _failures_file_lock:
            seen = {e["id"] for e in entries}
            kept += [e for e in read_failures(folder) if e["id"] not in seen]      # saved during the replay: kept, not counted
            (folder / "journal-failures.jsonl").write_text(
                "".join(json.dumps(e, ensure_ascii=False, default=str) + "\n" for e in kept), encoding="utf-8")
    return {"replayed": done, "still_failing": still}


def problem(what: str, e: Exception, today: date | None = None) -> str:
    """A capture failure, written to the engine log and returned as the line shown in Telegram (decision 6A-5)."""
    day = (today or date.today()).strftime("%-d %b %Y")
    log.error("capture problem on %s: %s: %s: %s", day, what, type(e).__name__, e)
    return f"Capture problem on {day} ({what}): {type(e).__name__}. Stop check unaffected; details in the engine log"


# ---------------- articles ----------------

def add_articles(journal: Journal, rows: list[dict]) -> dict:
    """Archive the articles research used (decision 6A-7/8). Rows need `url` and `symbol`. Each new article is queued
    for the engine to download in full (articles.py); text sent with the row is kept as it is."""
    good, bad = [], 0
    for r in rows:
        if not (r.get("url") and r.get("symbol")):
            bad += 1
            continue
        good.append({**{k: r.get(k) for k in ("symbol", "isin", "url", "title", "site", "published", "fetched_at",
                                               "summary", "model", "mode", "run_id") if r.get(k) is not None},
                     "symbol": str(r["symbol"]).upper(), "url": r["url"], "text": r.get("text") or ""})
    added = journal.add_articles(good) if good else 0
    return {"received": len(rows), "added": added, "duplicates": len(good) - added, "rejected": bad}


# ---------------- daily risk snapshot ----------------

def snapshot_rows(summary: dict, today: date) -> list[dict]:
    """One row per open position from a sync summary: what the system believed that day."""
    heat = (summary.get("heat") or {}).get("pct")
    rows = []
    for p in summary.get("positions", []):
        if (p.get("qty") or 0) <= 0:
            continue
        rows.append({"date": today.isoformat(), "isin": p["isin"], "symbol": p["symbol"], "qty": p["qty"],
                     "avg": p.get("avg"), "price": p.get("price"), "current_r": p.get("current_r"),
                     "thesis": p.get("thesis"), "thesis_source": p.get("source"),
                     "gtt_triggers": json.dumps(p.get("gtt_triggers") or []),
                     "breakeven_status": p.get("breakeven_status"), "risk_pct": p.get("risk_pct"), "heat_pct": heat})
    return rows


IST = timezone(timedelta(hours=5, minutes=30))     # India has no daylight saving; the container clock may be UTC


def now_ist() -> datetime:
    return datetime.now(IST)


def record_snapshots(journal: Journal, summary: dict, today: date, cutoff: str = "16:15",
                     now: datetime | None = None) -> int:
    """Rows actually stored (decisions 6A-9, O-2). Before the cutoff (Indian time) the snapshot is provisional and the
    next run replaces it; the first run at or after the cutoff is final and is never replaced."""
    rows = snapshot_rows(summary, today)
    if not rows:
        return 0
    t = (now or now_ist()).astimezone(IST)
    h, m = (int(x) for x in cutoff.split(":"))
    final = (t.hour, t.minute) >= (h, m)
    return journal.add_snapshots(rows, taken_at=t.isoformat(timespec="seconds"), final=final)


# ---------------- your reasons: one per ORDER (decision O-1) ----------------

PLACEHOLDER = {"", "x", "d", "-"}


def _base(symbol: str) -> str:
    return symbol.upper().split("-")[0]


def trades_for(store, symbol: str) -> list:
    """All trades in a stock (series suffixes like -BE ignored), oldest first."""
    want = _base(symbol)
    return sorted((t for t in store.trades() if _base(t.symbol) == want), key=lambda t: t.sort_key)


def order_key(t) -> str:
    """Fills of one order share Kite's order ID. Without one, each fill stands alone."""
    if (t.order_id or "").lower() not in PLACEHOLDER:
        return f"order:{t.order_id}"
    if (t.trade_id or "").lower() not in PLACEHOLDER:
        return f"trade:{t.trade_id}"
    return f"row:{t.symbol}|{t.side}|{t.trade_date}|{t.qty:g}|{t.price}|{t.exec_time}"


def orders(trades) -> list[dict]:
    """Trades grouped into orders, oldest first: total quantity, average price, number of fills."""
    by: dict[str, dict] = {}
    for t in sorted(trades, key=lambda x: x.sort_key):
        k = order_key(t)
        o = by.setdefault(k, {"key": k, "symbol": t.symbol, "isin": t.isin, "side": t.side, "qty": 0.0, "value": 0.0,
                              "fills": 0, "first_date": t.trade_date, "last_date": t.trade_date, "trade_ids": [],
                              "sort": t.sort_key})
        o["qty"] += t.qty
        o["value"] += t.qty * t.price
        o["fills"] += 1
        o["last_date"] = max(o["last_date"], t.trade_date)
        o["trade_ids"].append(t.trade_id)
        o["sort"] = max(o["sort"], t.sort_key)
    out = sorted(by.values(), key=lambda o: o["sort"])
    for o in out:
        o["price"] = o["value"] / o["qty"] if o["qty"] else 0.0
    return out


def with_refs(journal: Journal, os_: list[dict]) -> list[dict]:
    for o in os_:
        o["ref"] = journal.order_ref(o["key"], o["symbol"], o["side"], o["first_date"].isoformat())
    return os_


def explained_refs(journal: Journal, os_: list[dict]) -> set[str]:
    """Orders that have a reason: by reference, or (older reasons) by one of the order's trade IDs."""
    rows = journal.db.execute("SELECT order_ref, trade_id FROM decisions WHERE kind IN ('buy','sell')").fetchall()
    refs = {r["order_ref"] for r in rows if r["order_ref"]}
    tids = {r["trade_id"] for r in rows if r["trade_id"]}
    return {o["ref"] for o in os_ if o["ref"] in refs or any(t in tids for t in o["trade_ids"] if t)}


def describe(o: dict, with_symbol: bool = True) -> str:
    verb = "Bought" if o["side"] == "buy" else "Sold"
    fills = f" ({o['fills']} fills)" if o["fills"] > 1 else ""
    sym = f" <b>{esc(o['symbol'])}</b>" if with_symbol else ""
    return f"{verb}{sym} {o['qty']:g} @ ₹{o['price']:,.2f} on {o['first_date'].strftime('%-d %b %Y')}{fills}"


def check_reason(store, text: str, example: str = "/reason T41 breakout on volume") -> str | None:
    """None if the reason is acceptable, else the reply asking you to fix it (decision 6A-G: at most N words)."""
    limit = store.settings().reason_max_words
    n = len((text or "").split())
    if not n:
        return f"Give a reason, for example <code>{esc(example)}</code>"
    if n > limit:
        return f"That reason has {n} words; the limit is {limit}. Please shorten it and send it again."
    return None


def save_reason(store, journal: Journal, o: dict, text: str) -> dict:
    """Record the reason for one order. An order keeps its first reason: no corrections (decision 6A-12)."""
    existing = journal.reason_for_ref(o["ref"])
    if existing or o["ref"] in explained_refs(journal, [o]):
        shown = existing["text"] if existing else "(recorded earlier)"
        return {"ok": False, "message": f"{o['ref']} already has a reason: {esc(shown)}. Reasons are not changed."}
    first_tid = next((t for t in o["trade_ids"] if t), "")
    j = journal.add_decision(o["symbol"], text, kind=o["side"], isin=o["isin"], trade_id=first_tid, order_ref=o["ref"])
    return {"ok": True, "id": j, "kind": o["side"], "ref": o["ref"], "trade_id": first_tid,
            "message": f"✅ {o['ref']} · {describe(o)}: {esc(text)}"}


def add_reason(store, journal: Journal, symbol: str, text: str, side: str = "buy") -> dict:
    """/why: the reason for the latest buy (or sell) ORDER of a stock. Returns {ok, message, ...} (Telegram HTML)."""
    text = (text or "").strip()
    bad = check_reason(store, text, "/why ASIANPAINT breakout on volume")
    if bad:
        return {"ok": False, "message": bad}
    ts = trades_for(store, symbol)
    if not ts:
        from . import core as core_
        if side == "buy" and core_.is_core(store, journal, symbol):          # v0.10.0: a core stock has no orders here
            sym = symbol.strip().upper()
            j = journal.add_decision(sym, text, kind="buy")
            return {"ok": True, "id": j, "kind": "buy",
                    "message": f"🏛 Saved your reason for {esc(sym)} (core stock: kept for the stock, not for an order). "
                               f"The thesis check reads it from now on."}
        return {"ok": False, "message": f"I have no trades for {esc(symbol.upper())}, so there is nothing to attach a reason to. Check the symbol."}
    same = [o for o in with_refs(journal, orders(ts)) if o["side"] == side]
    if not same:
        j = journal.add_decision(ts[-1].symbol, text, kind="note", isin=ts[-1].isin)
        return {"ok": True, "id": j, "kind": "note", "message": f"📝 No {side} found for {esc(ts[-1].symbol)}: saved as a note instead."}
    return save_reason(store, journal, same[-1], text)


def cmd_reason(store, journal: Journal | None, args: list[str]) -> str:
    """/reason T41 text: the reason for one order, by its reference."""
    if not store.settings().capture_enabled:
        return "Capture is switched off. Turn it on with: settings --capture-enabled on"
    journal = journal or journal_for(store)
    if not args:
        return "Usage: <code>/reason T41 your reason</code> · <code>/noreason</code> lists the orders and their references"
    ref, text = args[0].upper(), " ".join(args[1:]).strip()
    known = journal.order_by_ref(ref)
    if not known:
        return f"I don't know {esc(ref)}. Send <code>/noreason</code> to see the references."
    bad = check_reason(store, text)
    if bad:
        return bad
    o = next((x for x in with_refs(journal, orders(trades_for(store, known["symbol"]))) if x["ref"] == ref), None)
    if o is None:
        return f"{esc(ref)} no longer matches a trade in your history."
    return save_reason(store, journal, o, text)["message"]


def unexplained(store, journal: Journal, today: date, symbol: str | None = None) -> list[dict]:
    """Orders without a reason, within /noreason's scope (decision 6A-11b): every order in stocks you hold now,
    plus sales from the last N days (settings noreason_sold_days)."""
    from .ledger import build_ledgers
    st = store.settings()
    trades = store.trades()
    held = {_base(lg.symbol) for lg in build_ledgers(trades, st, store.stops()).values() if lg.held}
    since = today - timedelta(days=st.noreason_sold_days)
    os_ = with_refs(journal, orders(trades))
    done = explained_refs(journal, os_)
    out = [o for o in os_ if o["ref"] not in done and (_base(o["symbol"]) in held or (o["side"] == "sell" and o["last_date"] >= since))]
    if symbol:
        out = [o for o in out if _base(o["symbol"]) == _base(symbol)]
    return out


def cmd_noreason(store, journal: Journal | None, args: list[str], today: date, page_chars: int = 3300) -> str:
    """/noreason [STOCK] [page]: orders without a reason, grouped by stock, newest first, with their references."""
    if not store.settings().capture_enabled:
        return "Capture is switched off. Turn it on with: settings --capture-enabled on"
    journal = journal or journal_for(store)
    symbol, page = None, 1
    for a in args:
        if a.isdigit():
            page = max(1, int(a))
        else:
            symbol = a
    st = store.settings()
    rows = unexplained(store, journal, today, symbol)
    scope = (f"orders in stocks you hold + sales in the last {st.noreason_sold_days} days"
             + (f", {esc(symbol.upper())} only" if symbol else ""))
    if not rows:
        return f"✅ Every order has a reason ({scope})."
    by_stock: dict[str, list] = {}
    for o in sorted(rows, key=lambda x: x["sort"], reverse=True):
        by_stock.setdefault(_base(o["symbol"]), []).append(o)
    lines = []
    for sym in sorted(by_stock):
        lines.append(f"<b>{esc(sym)}</b>")
        lines += [f"  {o['ref']} · {describe(o, with_symbol=False)}" for o in by_stock[sym]]
    pages, cur, size = [], [], 0                                   # split into pages that fit one Telegram message
    for ln in lines:
        if size + len(ln) > page_chars and cur:
            pages.append(cur); cur, size = [], 0
        cur.append(ln); size += len(ln) + 1
    pages.append(cur)
    page = min(page, len(pages))
    head = f"✍️ <b>Orders without a reason</b> · {len(rows)}"
    foot = [f"<i>Reply <code>/reason T41 your reason</code>. Scope: {scope}.",
            f"Page {page} of {len(pages)}" + (f" · <code>/noreason {(symbol + ' ') if symbol else ''}{page + 1}</code> for more" if page < len(pages) else "") + "</i>"]
    return "\n".join([head, ""] + pages[page - 1] + [""] + foot)


def show_reasons(journal: Journal, symbol: str, limit: int = 5) -> str:
    want = _base(symbol)
    rows = [d for d in journal.decisions() if _base(d["symbol"]) == want][:limit]
    if not rows:
        return (f"No reason recorded for {esc(symbol.upper())}. Add one: "
                f"<code>/why {esc(symbol.upper())} your reason</code> or <code>/noreason {esc(symbol.upper())}</code>")
    lines = [f"✍️ <b>{esc(symbol.upper())}: your reasons</b>"]
    for d in rows:
        ref = f"{d['order_ref']} · " if d.get("order_ref") else ""
        lines.append(f"• {ref}{d['created_at'][:10]} ({d['kind']}): {esc(d['text'])}")
    return "\n".join(lines)


def cmd_why(store, journal: Journal | None, args: list[str]) -> str:
    """/why STOCK [buy|sell] reason (the latest order)  ·  /why STOCK (show)."""
    if not store.settings().capture_enabled:
        return "Capture is switched off. Turn it on with: settings --capture-enabled on"
    if journal is None:
        journal = journal_for(store)
    if not args:
        return "Usage: <code>/why STOCK reason</code> (latest buy) · <code>/why STOCK sell reason</code> · <code>/why STOCK</code> to show"
    symbol, rest = args[0], args[1:]
    side = "buy"
    if rest and rest[0].lower() in ("sell", "sold", "buy", "bought"):
        side = "sell" if rest[0].lower() in ("sell", "sold") else "buy"
        rest = rest[1:]
    if not rest:
        return show_reasons(journal, symbol)
    return add_reason(store, journal, symbol, " ".join(rest), side)["message"]


def reason_prompts(store, journal: Journal, today: date, positions: list[dict], sent: bool = True) -> list[str]:
    """Lines for the stop check: each recent ORDER without a reason, with its reference (decision 6A-11c), plus a
    one-time note pointing to /noreason for holdings that have orders without a reason.
    `sent=False` (a check run from the Mac, not sent to Telegram): the one-time note is not used up (DF-1)."""
    st = store.settings()
    os_ = with_refs(journal, orders(store.trades()))
    done = explained_refs(journal, os_)
    recent = [o for o in os_ if o["ref"] not in done and 0 <= (today - o["last_date"]).days <= st.prompt_days]
    out = [f"• {o['ref']} · {describe(o)}: reply <code>/reason {o['ref']} your reason</code>"
           for o in sorted(recent, key=lambda x: x["sort"], reverse=True)][:st.prompt_max]
    if not journal.get_meta("why_backfill_sent"):
        held = {_base(p["symbol"]) for p in positions if (p.get("qty") or 0) > 0}
        missing = sorted({_base(o["symbol"]) for o in os_ if o["ref"] not in done} & held)
        if missing:
            out.append(f"• {len(missing)} stock{'s' if len(missing) != 1 else ''} you hold ha{'ve' if len(missing) != 1 else 's'} "
                       f"orders with no recorded reason ({esc(', '.join(missing[:12]))}{'…' if len(missing) > 12 else ''}). "
                       f"When you have time: <code>/noreason</code> (sent once)")
            if sent:
                journal.set_meta("why_backfill_sent", today.isoformat())  # only once it has actually been shown
    return out
