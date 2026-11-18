"""HTTP API used by n8n (and later the web app). Private: reachable only inside Docker and from this Mac."""
from __future__ import annotations

import os
import threading
from datetime import date, timedelta
from typing import Optional

from fastapi import Query

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from .bhavcopy import fetch_days, fetch_range
from .kite import KiteClient, KiteError
from .store import Store
from .sync import evaluate_all, run_sync

DB_PATH = os.environ.get("DB_PATH", "/data/risk.db")
ENGINE_KEY = os.environ.get("ENGINE_KEY", "")
KITE_API_KEY = os.environ.get("KITE_API_KEY", "")

app = FastAPI(title="Risk engine", version="0.6.0")
_backfill = {"running": False, "log": []}


def store() -> Store:
    return Store(DB_PATH)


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
    try:
        return run_sync(st, KiteClient(KITE_API_KEY, sess["access_token"]), fetch_prices=prices)
    except KiteError as e:
        return {"ok": False, "reason": "kite_error", "detail": str(e),
                "message": f"⚠️ Stop check failed: Kite said {e}. Try logging in again."}


class CommandIn(BaseModel):
    text: str


@app.post("/command", dependencies=[Depends(auth)])
def command(body: CommandIn):
    """/size, /stop, /risk, /review from Telegram (n8n forwards the message text). Returns Telegram HTML."""
    from .live import handle_command
    return {"ok": True, "message": handle_command(store(), body.text)}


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
        variants = [v for v in SETS[mode] if v.key == BASELINE[mode]] + \
                   [parse_spec(sp, mode, f"custom{i + 1}", f"Custom {i + 1}") for i, sp in enumerate(variant)]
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
