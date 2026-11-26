"""HTTP API used by n8n (and later the web app). Private: reachable only inside Docker and from this Mac."""
from __future__ import annotations

import contextvars
import os
import threading
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Optional

from pathlib import Path

from fastapi import Query

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from .bhavcopy import fetch_days, fetch_range
from .journal import Journal
from .kite import KiteClient, KiteError
from .store import Store
from .sync import evaluate_all, run_sync

DB_PATH = os.environ.get("DB_PATH", "/data/risk.db")
ENGINE_KEY = os.environ.get("ENGINE_KEY", "")
KITE_API_KEY = os.environ.get("KITE_API_KEY", "")

JOURNAL_PATH = os.environ.get("JOURNAL_PATH", "")

app = FastAPI(title="Risk engine", version="0.10.0", docs_url=None, redoc_url=None, openapi_url=None)   # P12: no open pages
_backfill = {"running": False, "log": []}
_filings = {"running": False, "last": None}
_filings_lock = threading.Lock()


def store() -> Store:
    return Store(DB_PATH)


_opened_journals: contextvars.ContextVar = contextvars.ContextVar("opened_journals", default=None)


def _journal_path() -> str:
    return JOURNAL_PATH or str(Path(DB_PATH).with_name("journal.db"))


def journal(timeout: float | None = None) -> Journal:
    """journal.db (and the reports folder) live next to risk.db in the data volume. Inside a request or a background
    job the connection is closed when it ends (`_journal_scope`), so no write can stay open and lock the journal."""
    j = Journal(_journal_path(), timeout=store().settings().journal_busy_seconds if timeout is None else timeout)
    opened = _opened_journals.get()
    if opened is not None:
        opened.append(j)
    return j


@contextmanager
def _journal_scope():
    """Every journal opened inside is closed at the end (DF-3, 20 Nov: an unclosed connection kept journal.db locked)."""
    opened: list[Journal] = []
    token = _opened_journals.set(opened)
    try:
        yield
    finally:
        _opened_journals.reset(token)
        for j in opened:
            j.close()


@app.middleware("http")
async def _close_journals_after_request(request, call_next):
    with _journal_scope():
        return await call_next(request)


def auth(x_engine_key: Optional[str] = Header(default=None)):
    if not ENGINE_KEY or x_engine_key != ENGINE_KEY:
        raise HTTPException(status_code=401, detail="Missing or wrong X-Engine-Key")


class SessionIn(BaseModel):
    access_token: str
    user_id: str = ""
    date: Optional[str] = None


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/session", dependencies=[Depends(auth)])
def set_session(body: SessionIn):
    d = body.date or date.today().isoformat()
    store().set_session(d, body.access_token.strip(), body.user_id)
    return {"ok": True, "date": d}


@app.post("/sync", dependencies=[Depends(auth)])
def sync(prices: bool = True):
    st = store()
    sess = st.session(date.today().isoformat())
    if not sess:
        return {"ok": False, "reason": "not_logged_in", "message": "⚠️ Stop check skipped: no Kite login today."}
    j, capture_note = _capture_journal(st)
    fj = None
    if st.settings().filings_enabled:                                     # 6B: the filings section of the stop check
        try:
            fj = j or journal()
        except Exception as e:
            from . import capture
            capture_note = capture_note or capture.problem("journal could not be opened", e)
    try:
        out = run_sync(st, KiteClient(KITE_API_KEY, sess["access_token"]), fetch_prices=prices, journal=j,
                       filings_journal=fj)
        if j is not None:                                                 # bring back failed journal writes (DF-4)
            replay_line = _replay_failed_writes(st)
            if replay_line:
                out["message"] += f"\n\n{replay_line}"
        if capture_note:                                                  # the journal could not be opened: say so, carry on
            out["issues"].append(capture_note)
            out["message"] += f"\n\n⚠️ {capture_note}"
        return out
    except KiteError as e:
        return {"ok": False, "reason": "kite_error", "detail": str(e),
                "message": f"⚠️ Stop check failed: Kite said {e}. Try logging in again."}


REPLAY_TIMEOUT = 2.0          # seconds each replayed write waits for a lock (the stop check must not be held up)
REPLAY_BUDGET = 15.0          # seconds for the whole replay; what is left waits for the next stop check


def _replay_failed_writes(st: Store) -> str | None:
    """Replay the writes saved in failed/ (decision DF-4, engine part). Returns a line for the stop-check message when
    anything was replayed or is still failing; None when there was nothing to do. Never raises."""
    import html as _html
    from . import capture
    folder = capture.failure_folder(DB_PATH)
    if folder is None:
        return None
    try:
        r = capture.replay_failures(st, journal(timeout=REPLAY_TIMEOUT), folder, budget_seconds=REPLAY_BUDGET)
    except Exception as e:
        return "⚠️ " + _html.escape(capture.problem("replaying failed journal writes", e), quote=False)
    if not r["replayed"] and not r["still_failing"]:
        return None
    line = f"🔁 Journal: {r['replayed']} failed write{'s' if r['replayed'] != 1 else ''} brought back"
    if r["still_failing"]:
        line += (f"; ⚠️ {r['still_failing']} still failing (on the Mac: <code>eng journal-replay --list</code>; "
                 f"they are tried again at the next stop check)")
    return line


def _capture_journal(st: Store):
    """(journal, note). Capture is off until you switch it on; if the journal cannot be opened the stop check
    still runs, without capture, and the note says so."""
    if not st.settings().capture_enabled:
        return None, None
    try:
        return journal(), None
    except Exception as e:
        from . import capture
        return None, capture.problem("journal could not be opened", e)


class CommandIn(BaseModel):
    text: str


@app.post("/command", dependencies=[Depends(auth)])
def command(body: CommandIn):
    """/size, /stop, /risk, /review from Telegram (n8n forwards the message text). Returns Telegram HTML."""
    from .live import handle_command
    st = store()
    j = journal() if st.settings().capture_enabled else None
    reply = handle_command(st, body.text, journal=j)
    document = _full_document(body.text)
    if j is not None and not reply.startswith("Unknown command"):
        from . import capture
        try:
            capture.log_message(j, reply, workflow="risk_engine", known=capture.known_symbols(st, journal=j),
                                dedupe_minutes=st.settings().dedupe_minutes)
        except Exception as e:                                           # the reply still goes out, with a note
            capture.save_failure(capture.failure_folder(DB_PATH), "command reply",
                                 {"kind": "message", "text": reply, "workflow": "risk_engine",
                                  "sent_at": __import__("risk_engine.journal", fromlist=["ist_now"]).ist_now().isoformat(timespec="seconds")}, e)
            reply += f"\n\n⚠️ {capture.problem('reply not logged', e)}"
    if body.text.strip().lower().startswith("/thesis") and reply.startswith("🔎"):
        _start_ai(st)                                                   # v0.8: run the queued thesis check now
    out = {"ok": True, "message": reply}
    if document:
        out["document"] = document                                    # n8n sends it with Telegram's send-document
    return out


def _full_document(text: str) -> dict | None:
    """For /full_A12, /full A12, /full STOCK kind: the full analysis as a .md file (filename + base64 content)."""
    import base64
    parts = text.strip().split()
    if not parts or not parts[0].lower().split("@")[0].startswith("/full"):
        return None
    from .delivery import full_target
    p = Path(JOURNAL_PATH or str(Path(DB_PATH).with_name("journal.db")))
    if not p.exists():
        return None
    a, _ = full_target(journal(), parts[0].lower().split("@")[0], parts[1:])
    if a is None:
        return None
    name = f"{a['id']}-{a['symbol']}-{a['kind']}-{a['period'] or 'na'}.md"
    from .evals import report_md                                      # v0.9: the code checks, when they ran (V9-4)
    body = (a["body_md"] or "") + report_md(journal(), a["id"])
    return {"filename": name, "mime": "text/markdown", "base64": base64.b64encode(body.encode()).decode()}


@app.get("/report", dependencies=[Depends(auth)])
def report():
    s, evaluated = evaluate_all(store())
    return {"positions": [{**{k: getattr(e["view"], k) for k in (
        "symbol", "key", "qty", "avg", "price", "current_r", "peak_r", "highest_tranche_stop", "ladder_stop", "budget_floor",
        "previous_stop", "final", "source", "breakeven_held", "breakeven_trade", "breakeven_status", "locked_r", "risk_pct", "checks")},
        "sources": e["sources"]} for e in evaluated if e["view"].qty > 0]}


@app.post("/prices/backfill", dependencies=[Depends(auth)])
def backfill(since: Optional[str] = None, refill: bool = False):
    """Download NSE closes in the background (about 0.6 s per trading day).
    `since=YYYY-MM-DD` adds days not yet stored; `refill=true` re-downloads days stored without series/volume,
    replacing each with complete rows for the series in settings."""
    if _backfill["running"]:
        return {"ok": False, "reason": "already_running"}
    if not refill and not since:
        raise HTTPException(status_code=400, detail="Give since=YYYY-MM-DD, or refill=true")

    def work():
        _backfill.update(running=True, log=[])
        totals = {"days": 0, "kept": 0, "dropped": 0}

        def save(d, rows, replace):
            k, x = st.add_price_day(d.isoformat(), rows, replace=replace)
            totals.update(days=totals["days"] + 1, kept=totals["kept"] + k, dropped=totals["dropped"] + x)
        try:
            st = store()
            if refill:
                days = [date.fromisoformat(d) for d in st.days_needing_refill()]
                _backfill["log"].append(f"refilling {len(days)} days")
                fetch_days(days, log=_backfill["log"].append, on_day=lambda d, rows: save(d, rows, True))
            else:
                fetch_range(date.fromisoformat(since), date.today() - timedelta(days=1), st.price_dates(),
                            log=_backfill["log"].append, on_day=lambda d, rows: save(d, rows, False))
            _backfill["log"].append(f"done: {totals['days']} days, {totals['kept']:,} rows kept, {totals['dropped']:,} dropped")
        except Exception as e:
            _backfill["log"].append(f"stopped: {e}")
        finally:
            _backfill["running"] = False

    threading.Thread(target=work, daemon=True).start()
    return {"ok": True, "mode": "refill" if refill else f"since {since}"}


@app.get("/prices/backfill", dependencies=[Depends(auth)])
def backfill_status():
    return {"running": _backfill["running"], "log": _backfill["log"][-20:], "stored": store().price_stats()}


@app.get("/replay", dependencies=[Depends(auth)])
def replay_api(mode: str = "weekly", symbol: Optional[str] = None, variant: Optional[list[str]] = Query(default=None)):
    from .replay import BASELINE, SETS, actual_summary, parse_spec, replay, summarise
    if mode not in SETS:
        raise HTTPException(status_code=400, detail="mode must be daily or weekly")
    variants = list(SETS[mode])
    if variant:
        try:
            variants = [v for v in SETS[mode] if v.key == BASELINE[mode]] + \
                       [parse_spec(sp, mode, f"custom{i + 1}", f"Custom {i + 1}") for i, sp in enumerate(variant)]
        except (ValueError, IndexError) as e:                                # P11: a bad spec is the caller's mistake
            raise HTTPException(status_code=400, detail=f"Bad variant: {e}") from None
    st = store()
    results, excluded = replay(st.trades(), st.price_rows, st.settings(), st.stops(), mode=mode, variants=variants, only=symbol)
    return {
        "mode": mode,
        "variants": [{"key": v.key, "name": v.name, "spec": v.describe()} for v in variants],
        "summary": summarise(results, variants, BASELINE[mode]),
        "actual": actual_summary(results),
        "positions": [{"symbol": r.symbol, "isin": r.key, "planned_risk": r.planned_risk, "from": r.first, "to": r.last,
                       "actual": {"pnl": r.actual.pnl, "r": r.actual.r, "held": r.actual.held_qty},
                       "variants": {k: {"pnl": o.pnl, "r": o.r, "exits": o.stops, "whipsaws": o.whipsaws, "held": o.held_qty,
                                        "initial_stops": o.initial,
                                        "events": [e.__dict__ for e in o.events if e.kind in ("stop", "disaster", "ignored-sell")]}
                                    for k, o in r.variants.items()}} for r in results],
        "excluded": [e.__dict__ for e in excluded],
    }


# ---------- Stage 6B: filings ----------

class FetchIn(BaseModel):
    mode: str = "evening"            # morning | evening | saturday
    watchlist: list[str] = []        # symbols from the Stock Names sheet (holdings are added automatically)
    holdings: bool = True
    wait: bool = False               # True: run now and return the summary (CLI, tests); False: run in the background
    sectors: dict[str, str] = {}     # v0.8: Stock Names column sector_index ({SYMBOL: NSE index name})
    core: Optional[list[str]] = None  # v0.10.0: Stock Names rows with status or stock_type `core` (None: keep the last list)


def _run_filings(kind: str, symbols: list[str], mode: str, isin_map: dict):
    """One filings job at a time. The summary is kept for /filings/status (no secrets are involved)."""
    from .filings import FilingsService
    if not _filings_lock.acquire(blocking=False):
        return {"ok": False, "reason": "already_running"}
    _filings["running"] = True
    try:
        with _journal_scope():
            svc = FilingsService(journal(), isin_map=isin_map)
            out = svc.fetch(symbols, mode=mode) if kind == "fetch" else svc.backfill(symbols, round_=mode)
            out["kind"] = kind
            _filings["last"] = out
            _after_filings(kind, out, symbols)
            return out
    except Exception as e:                                  # reported, never fatal
        _filings["last"] = {"kind": kind, "error": f"{type(e).__name__}: {e}"}
        return _filings["last"]
    finally:
        _filings["running"] = False
        _filings_lock.release()


def _filings_symbols(st: Store, watchlist: list[str], holdings: bool) -> list[str]:
    """Holdings first (sorted), then 🏛 core stocks (v0.10.0, with core_enabled), then watchlist stocks (sorted): the
    fetch and back-fill order (decision R10; answer 6 of v0.10.0)."""
    from . import core as core_
    from .filings import holdings_symbols
    held = holdings_symbols(st) if holdings else []
    core = [s for s in core_.core_list(st, journal()) if s not in held]
    watch = sorted({x.strip().upper() for x in watchlist if x and x.strip()} - set(held) - set(core))
    return held + core + watch


def _remember_watchlist(watchlist: list[str]):
    """n8n sends the Stock Names `watch` rows with each fetch; the 4:15 PM message and the brief use the last list."""
    if watchlist:
        journal().set_meta("watchlist", sorted({x.strip().upper() for x in watchlist if x and x.strip()}))


def _remember_core(core: list[str] | None):
    """v0.10.0: n8n sends the core rows with each fetch; kept even while core_enabled is off, used only when on."""
    if core is not None:
        from . import core as core_
        core_.remember(journal(), core)


def _remember_sectors(sectors: dict[str, str]) -> dict | None:
    """v0.8: the sheet's sector_index column, kept when sector context is on. Unknown names are reported, not guessed."""
    st = store()
    if not sectors or not st.settings().sector_enabled:
        return None
    from . import sector
    return sector.set_map(st, journal(), sectors)


def _filings_job(kind: str, body_symbols: list[str], mode: str, holdings: bool, wait: bool):
    st = store()
    if not st.settings().filings_enabled:
        return {"ok": False, "reason": "disabled",
                "message": "Filings are switched off. Turn on with: settings --filings-enabled on"}
    symbols = _filings_symbols(st, body_symbols, holdings)
    if not symbols:
        return {"ok": False, "reason": "no_symbols"}
    if _filings["running"]:
        return {"ok": False, "reason": "already_running"}
    if wait:
        return {"ok": True, **_run_filings(kind, symbols, mode, st.isin_map())}
    threading.Thread(target=_run_filings, args=(kind, symbols, mode, st.isin_map()), daemon=True).start()
    return {"ok": True, "started": True, "kind": kind, "mode": mode, "symbols": len(symbols)}


@app.post("/filings/fetch", dependencies=[Depends(auth)])
def filings_fetch(body: FetchIn):
    """Fetch NSE filings for holdings and watchlist (morning 8:30, evening 4:05 PM, Saturday 8:30)."""
    from .filings import MODES
    if body.mode not in MODES or body.mode == "backfill":
        raise HTTPException(status_code=400, detail="mode must be morning, evening or saturday")
    if store().settings().filings_enabled:
        _remember_watchlist(body.watchlist)
    _remember_core(body.core)
    _remember_sectors(body.sectors)
    return _filings_job("fetch", body.watchlist, body.mode, body.holdings, body.wait)


@app.post("/filings/backfill", dependencies=[Depends(auth)])
def filings_backfill(body: FetchIn, round: Optional[int] = None):
    """Back-fill (decision 6B-4): round 1 = 13 months of filings and the latest 4 quarters for every stock, holdings
    first; round 2 = the 4 quarters before, only once round 1 is done for all. No round given: the next one due."""
    if round not in (None, 1, 2):
        raise HTTPException(status_code=400, detail="round must be 1 or 2 (or left out)")
    return _filings_job("backfill", body.watchlist, round, body.holdings, body.wait)


@app.get("/filings/status", dependencies=[Depends(auth)])
def filings_status():
    j = journal()
    return {"running": _filings["running"], "last": _filings["last"], "last_run": j.get_meta("filings:last_run"),
            "stored": {k: v for k, v in j.stats().items() if k in ("filings", "results", "calendar", "corporate_actions", "ownership")}}


# ---------- Stage 6B/6C: documents and the Gemini key check ----------

@app.post("/documents/collect", dependencies=[Depends(auth)])
def documents_collect(symbol: Optional[str] = None, limit: int = 10, kinds: str = "transcript,presentation,results_pdf"):
    """Download and extract the next `limit` transcripts, presentations and results PDFs not stored yet."""
    from .documents import DocumentService
    if not store().settings().filings_enabled:
        return {"ok": False, "reason": "disabled", "message": "Filings are switched off. Turn on with: settings --filings-enabled on"}
    wanted = tuple(k.strip() for k in kinds.split(",") if k.strip())
    return {"ok": True, **DocumentService(journal()).collect(symbol.upper() if symbol else None, wanted, max(1, min(limit, 50)))}


@app.get("/gemini/status", dependencies=[Depends(auth)])
def gemini_status():
    """Whether the engine has a Gemini key. Never returns the key itself."""
    from .gemini import MODELS, GeminiClient
    return {"configured": GeminiClient().configured, "models": list(MODELS)}


@app.post("/gemini/ping", dependencies=[Depends(auth)])
def gemini_ping():
    """One tiny request to confirm the key and the model chain work (uses a few tokens of the free tier)."""
    from .gemini import GeminiClient, GeminiError
    c = GeminiClient()
    try:
        r = c.chat("Reply with exactly one word.", "Say: pong", max_tokens=16)
        return {"ok": True, "model": r.model, "skipped": c.dead}
    except GeminiError as e:
        return {"ok": False, "code": e.code, "error": str(e), "skipped": c.dead}


# ---------- Stage 6A: capture ----------

class MessageIn(BaseModel):
    text: str                        # the text as sent to Telegram (HTML is fine: links are kept)
    workflow: str = ""
    kind: Optional[str] = None
    symbols: Optional[list[str]] = None
    sent_at: Optional[str] = None
    telegram_id: Optional[str] = None
    from_user: bool = False          # True for something you typed (decision 6A-2)


class ArticlesIn(BaseModel):
    articles: list[dict]


class DecisionIn(BaseModel):
    symbol: str
    text: str
    side: str = "buy"                # buy | sell


def _capture_off():
    return {"ok": False, "reason": "disabled", "message": "Capture is switched off. Turn on with: settings --capture-enabled on"}


@app.post("/journal/message", dependencies=[Depends(auth)])
def journal_message(body: MessageIn):
    """n8n logs each message it sends (after sending; a logging failure must not stop the workflow)."""
    from . import capture
    st = store()
    if not st.settings().capture_enabled:
        return _capture_off()
    try:
        j = journal()
        mid = capture.log_message(j, body.text, body.workflow, body.kind, body.symbols, capture.known_symbols(st, journal=j),
                                  body.sent_at, body.telegram_id, from_user=body.from_user,
                                  dedupe_minutes=st.settings().dedupe_minutes)
    except Exception as e:
        payload = {"kind": "message", "text": body.text, "workflow": body.workflow, "msg_kind": body.kind,
                   "symbols": body.symbols, "telegram_id": body.telegram_id, "from_user": body.from_user,
                   "sent_at": body.sent_at or __import__("risk_engine.journal", fromlist=["ist_now"]).ist_now().isoformat(timespec="seconds")}
        return _saved_for_replay("journal message", payload, e)
    return {"ok": True, "id": mid, "stored": mid is not None}


def _saved_for_replay(what: str, payload: dict, e: Exception) -> dict:
    """The write failed inside the engine: keep the full payload and exact error for `journal-replay` (decision B2).
    n8n gets ok=false with saved_for_replay=true, so it does not need to keep its own copy."""
    from . import capture
    fid = capture.save_failure(capture.failure_folder(DB_PATH), what, payload, e)
    return {"ok": False, "saved_for_replay": fid is not None, "failure_id": fid, "error": f"{type(e).__name__}: {e}"}


@app.post("/journal/articles", dependencies=[Depends(auth)])
def journal_articles(body: ArticlesIn):
    """Stock Research archives the articles it used (text trimmed to 500 words here)."""
    from . import capture
    st = store()
    if not st.settings().capture_enabled:
        return _capture_off()
    try:
        out = capture.add_articles(journal(), body.articles)
    except Exception as e:
        return _saved_for_replay("journal articles", {"kind": "articles", "articles": body.articles}, e)
    out["download_started"] = _start_article_downloads(st)
    return {"ok": True, **out}


_articles = {"running": False, "last": None}
_articles_lock = threading.Lock()


def _start_article_downloads(st: Store) -> bool:
    """Download queued articles in the background (one job at a time). Returns False if a job is already running."""
    from . import articles
    if not _articles_lock.acquire(blocking=False):
        return False
    settings = st.settings()

    def work():
        _articles["running"] = True
        try:
            with _journal_scope():
                _articles["last"] = articles.run(journal(), settings, limit=500)
        except Exception as e:                                   # reported, never fatal
            _articles["last"] = {"error": f"{type(e).__name__}: {e}"}
            from . import capture
            capture.problem("article downloads", e)
        finally:
            _articles["running"] = False
            _articles_lock.release()
    threading.Thread(target=work, daemon=True).start()
    return True


@app.post("/journal/decision", dependencies=[Depends(auth)])
def journal_decision(body: DecisionIn):
    """The same as /why: attach your reason to the latest buy (or sell) of a stock."""
    from . import capture
    st = store()
    if not st.settings().capture_enabled:
        return _capture_off()
    if body.side not in ("buy", "sell"):
        raise HTTPException(status_code=400, detail="side must be buy or sell")
    try:
        return capture.add_reason(st, journal(), body.symbol, body.text, body.side)
    except Exception as e:
        return _saved_for_replay("journal decision", {"kind": "decision", "symbol": body.symbol, "text": body.text,
                                                       "side": body.side}, e)


@app.get("/journal/info", dependencies=[Depends(auth)])
def journal_info():
    j = journal()
    snaps = j.db.execute("SELECT COUNT(DISTINCT date) n, MIN(date) a, MAX(date) b FROM snapshots").fetchone()
    return {"stats": j.stats(), "snapshot_days": {"count": snaps["n"], "from": snaps["a"], "to": snaps["b"]},
            "article_downloads": {**j.article_status_counts(), "job_running": _articles["running"], "last_job": _articles["last"]},
            "filings_last_run": j.get_meta("filings:last_run"), "why_backfill_sent": j.get_meta("why_backfill_sent"),
            "capture_enabled": store().settings().capture_enabled}


# ---------- Stage 7 (v0.7): /day, /history, /alertstats ----------

def _readonly_journal(st: Store):
    """The journal if it exists (imported history counts even with capture off); never creates one."""
    return journal() if Path(JOURNAL_PATH or str(Path(DB_PATH).with_name("journal.db"))).exists() else None


@app.get("/day", dependencies=[Depends(auth)])
def day_api(day: str = Query(..., alias="date")):
    from . import timeline
    st = store()
    d = timeline.parse_date(day, date.today())
    if d is None or d > date.today():
        raise HTTPException(status_code=400, detail="date must be a past date such as 2024-06-14")
    data = timeline.day_data(st, _readonly_journal(st), d)
    return {"ok": True, "data": data, "message": timeline.render_day(data, st.price_stats().get("from"))}


@app.get("/history", dependencies=[Depends(auth)])
def history_api(symbol: str, days: int = 90):
    from . import timeline
    st = store()
    data = timeline.history_data(st, _readonly_journal(st), symbol, max(1, min(days, 1000)), date.today())
    return {"ok": True, "data": data, "message": timeline.render_history(data)}


@app.get("/alerts/effectiveness", dependencies=[Depends(auth)])
def alerts_effectiveness(days: int = 90):
    from . import timeline
    st = store()
    j = _readonly_journal(st)
    if j is None:
        return {"ok": True, "data": None, "message": timeline.cmd_alertstats(st, None, [], date.today())}
    data = timeline.alert_stats_data(st, j, max(5, min(days, 1000)), date.today())
    return {"ok": True, "data": data, "message": timeline.render_alert_stats(data)}


# ---------- Stage 6B delivery ----------

class BriefIn(BaseModel):
    watchlist: list[str] = []        # the Stock Names `watch` rows (optional: the last list sent is remembered)


@app.post("/brief", dependencies=[Depends(auth)])
def brief(body: BriefIn):
    """The 8:50 AM Morning Brief text (n8n sends it to Telegram). Announces filings not announced before."""
    from .delivery import morning_brief
    st = store()
    if not st.settings().filings_enabled:
        return {"ok": False, "reason": "disabled", "message": "Filings are switched off. Turn on with: settings --filings-enabled on"}
    _remember_watchlist(body.watchlist)
    text = morning_brief(st, journal(), date.today())
    _log_own(st, text, "morning_brief")
    return {"ok": True, "message": text}


def _log_own(st: Store, text: str, workflow: str):
    """The engine logs the messages it writes (capture on); a logging failure is saved for replay, never fatal."""
    if not st.settings().capture_enabled:
        return
    from . import capture
    try:
        j = journal()
        capture.log_message(j, text, workflow=workflow, known=capture.known_symbols(st, journal=j),
                            dedupe_minutes=st.settings().dedupe_minutes)
    except Exception as e:
        capture.save_failure(capture.failure_folder(DB_PATH), f"{workflow} message",
                             {"kind": "message", "text": text, "workflow": workflow}, e)


@app.get("/digest/filings", dependencies=[Depends(auth)])
def digest_filings(days: int = 7):
    """The opening of the Saturday digest: this week's results, announcements, ownership changes, next week's calendar."""
    from .delivery import weekly_filings
    st = store()
    if not st.settings().filings_enabled:
        return {"ok": False, "reason": "disabled", "message": ""}
    text = weekly_filings(st, journal(), date.today(), max(1, min(days, 31)))
    _log_own(st, text, "weekly_digest")
    return {"ok": True, "message": text}


# ---------- Stage 6C: the AI queue ----------

_ai = {"running": False, "last": None}
_ai_lock = threading.Lock()


def _after_filings(kind: str, out: dict, symbols: list[str]):
    """Queue AI work from a fetch (new results, quarters needing the PDF, material filings, calls) or, after back-fill
    round 1, the 4-quarter management back-fill; then start the queue. Only with analysis switched on."""
    st = store()
    if not st.settings().analysis_enabled:
        return
    from . import analyst
    try:
        j = journal()
        if kind == "fetch":
            analyst.enqueue_from_fetch(j, out)
        elif out.get("round") == 1 and out.get("done"):
            analyst.enqueue_from_fetch(j, {"needs_pdf": out.get("needs_pdf", [])}, backfill=True)
            from . import core as core_
            analyst.enqueue_mgmt_backfill(j, out["done"], core=core_.core_list(st, j))
        _start_ai(st)
    except Exception as e:
        from . import capture
        capture.problem("queueing AI work", e)


def _start_ai(st: Store) -> bool:
    from . import ai, analyst
    if not _ai_lock.acquire(blocking=False):
        return False

    def work():
        _ai["running"] = True
        try:
            with _journal_scope():
                _ai["last"] = ai.run(store(), journal(), analyst.HANDLERS)
        except Exception as e:
            _ai["last"] = {"error": f"{type(e).__name__}: {e}"}
            from . import capture
            capture.problem("AI queue", e)
        finally:
            _ai["running"] = False
            _ai_lock.release()
    threading.Thread(target=work, daemon=True).start()
    return True


# ---------- v0.8: weekly synthesis (holdings and watchlist), run by n8n on Saturdays and by /synth ----------

class SynthIn(BaseModel):
    stocks: list[dict] = []          # Stock Names rows: {"symbol", "status"} (held / empty / watch)
    symbols: list[str] = []          # or just these stocks (/synth STOCK)
    weeks: int = 1                   # how many weeks back, ending with the last Friday (first proof: 3)
    end: Optional[str] = None        # the Friday that ends the latest week (default: the last Friday)
    sectors: dict[str, str] = {}     # Stock Names column sector_index
    fresh: bool = False              # re-do weeks already done
    wait_seconds: int = 900          # how long /synthesis/run waits for another AI run to finish
    chat_id: str = ""                # echoed back, so n8n knows where to send the messages


def _synth_plan(st: Store, body: SynthIn) -> tuple[list[str], list[str]]:
    from .filings import holdings_symbols
    from .synthesis import week_ends
    if body.symbols:
        syms = [s.strip().upper() for s in body.symbols if s and s.strip()]
    else:
        rows = [r for r in body.stocks if str(r.get("symbol", "")).strip()]
        syms = {str(r["symbol"]).strip().upper() for r in rows
                if str(r.get("status", "")).strip().lower() in ("held", "", "watch")
                and str(r.get("stock_type", "")).strip().lower() != "core"} | set(holdings_symbols(st))
        if st.settings().core_enabled:                                     # v0.10.0: core rows too
            from . import core as core_
            syms |= set(core_.from_rows(rows)) | set(core_.core_list(st, journal()))
        syms = sorted(syms)
    today = date.fromisoformat(body.end) if body.end else date.today()
    return syms, week_ends(today, body.weeks)


def _synth_off(st: Store) -> dict | None:
    s = st.settings()
    if not (s.synthesis_enabled and s.analysis_enabled):
        return {"ok": False, "reason": "disabled",
                "message": "The weekly synthesis is switched off. Turn on from the Mac: settings --synthesis-enabled on (analysis must be on too)"}
    return None


def _unknown(st: Store, j, symbols: list[str]) -> list[str]:
    """P7 (v0.8.1.1, FX1): symbols the engine has never seen. Known = a trade, a Kite holding, an NSE price, a filing
    or calendar entry, or the watchlist. Archived articles do NOT count: n8n's news search archives whatever it finds
    under the symbol asked for, so an unknown symbol would otherwise look known by the time /synthesis/run checks."""
    known = set(st.isin_map()) | {t.symbol for t in st.trades()} | {r.get("symbol") for r in st.live().values()}
    known |= {str(x).upper() for x in (j.get_meta("watchlist") or [])}
    from . import core as core_
    known |= set(core_.core_list(st, j))                                   # v0.10.0: core stocks are known
    for table in ("filings", "calendar"):
        known |= {r[0] for r in j.db.execute(f"SELECT DISTINCT symbol FROM {table} WHERE symbol IS NOT NULL")}
    known |= {str(x).split("-")[0] for x in known if x}
    out = []
    for raw in symbols:
        s = str(raw or "").strip().upper()
        if s and s not in known and s.split("-")[0] not in known and not st.last_close(s):
            out.append(s)
    return out


def _unknown_symbols(st: Store, j, body: SynthIn) -> dict | None:
    """/synth STOCK for a stock the engine has never seen is refused instead of asking Gemini with no evidence."""
    bad = _unknown(st, j, body.symbols) if body.symbols else []
    if not bad:
        return None
    return {"ok": False, "reason": "unknown_symbol", "chat_id": body.chat_id,
            "message": f"I don't know {', '.join(bad)}: no trades, NSE prices or filings. Check the symbol"}


@app.post("/synthesis/prepare", dependencies=[Depends(auth)])
def synthesis_prepare(body: SynthIn):
    """Which weeks and stocks, and which stocks need a fresh news search (fewer than 2 archived articles in a week)."""
    from .synthesis import news_gaps
    st = store()
    off = _synth_off(st)
    if off:
        return off
    _remember_sectors(body.sectors)
    syms, ends = _synth_plan(st, body)
    j = journal()
    # P7 (FX1): never search news for an unknown symbol (its articles would make it look known). It stays in
    # "symbols" so that /synthesis/run refuses it; this endpoint answers ok, because n8n shows any refusal from here
    # as "switched off".
    unknown = _unknown(st, j, body.symbols) if body.symbols else []
    return {"ok": True, "ends": ends, "symbols": syms, "search": news_gaps(j, [s for s in syms if s not in unknown], ends),
            "unknown": unknown, "chat_id": body.chat_id, "fresh": body.fresh}


@app.post("/synthesis/run", dependencies=[Depends(auth)])
def synthesis_run(body: SynthIn):
    """Queue the weeks, run them now (waiting for another AI run to finish if needed), and return the messages."""
    import time as _t
    from . import ai, analyst
    from .synthesis import digest, queue_weeks
    st = store()
    off = _synth_off(st)
    if off:
        return off
    syms, ends = _synth_plan(st, body)
    j = journal()
    unknown = _unknown_symbols(st, j, body)
    if unknown:
        return unknown
    queue_weeks(j, syms, ends, fresh=body.fresh)
    deadline = _t.monotonic() + max(0, body.wait_seconds)
    while True:
        out = ai.run(st, j, analyst.HANDLERS, limit=len(syms) * len(ends) + 5)
        if not out.get("already_running") or _t.monotonic() > deadline:
            break
        _t.sleep(15)
    result = digest(st, j, syms, ends)
    for text in result.get("messages") or []:     # v0.10.1 P17: log the synthesis messages, as the stop check does
        _log_own(st, text, "weekly_synthesis")
    return {"ok": True, "run": {k: v for k, v in out.items() if k != "errors"}, "chat_id": body.chat_id, **result}


@app.post("/ai/run", dependencies=[Depends(auth)])
def ai_run():
    """Work through the AI queue now (n8n calls this on a schedule, so work stopped by the daily limit resumes)."""
    st = store()
    if not st.settings().analysis_enabled:
        return {"ok": False, "reason": "disabled", "message": "Analysis is switched off. Turn on with: settings --analysis-enabled on"}
    return {"ok": True, "started": _start_ai(st)}


@app.get("/ai/status", dependencies=[Depends(auth)])
def ai_status():
    from . import ai
    return {"running": _ai["running"], "last": _ai["last"], **ai.status(journal(), store().settings())}
