"""Replay lab: what would different stop rules have done with your real trades?

Two modes. **daily**: the thesis stop is checked on every daily close. **weekly**: on each week's last close (your
routine), selling at the next trading day's open (Monday). A disaster GTT, when used, works every day intraday in
both modes, like a real GTT on Zerodha's servers.

A variant is a combination of components, written as a spec string:
    tf=weekly,stop=atr:2,trail=ladder:1,exit=close+disaster,fill=next_open
  tf     daily | weekly
  stop   pct:10 | atr:K | swing | breakout | base | gap | low:N      (initial stop for buys without your chart stop)
  trail  ladder:T (trail T R below peak beyond the last step) | atr:K (peak − K × ATR) | none
  exit   close | close2 (two closes) | intraday | disaster (GTT only) | close+disaster | close2+disaster
  fill   next_open (default) | close                                    (when a close-based exit is sold)
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date as _date
from typing import Optional

from . import indicators as ind
from .ledger import build_ledgers
from .models import Ledger, Settings, Trade, Tranche
from .rules import evaluate

SPLIT_DROP = 0.60
MAX_START_GAP_DAYS = 4
MAX_FILL_GAP = 0.25
HISTORY_DAYS = 420            # calendar days of history before the first buy, for indicators
MAX_CHART_DIST = 0.25         # a chart level more than 25% below the buy…
MAX_CHART_ATR = 2.5           # …or more than 2.5 ATR below it is too far: fall back to ATR


@dataclass
class Spec:
    key: str
    name: str
    tf: str = "weekly"
    stop: tuple = ("pct", 10.0)
    trail: tuple = ("ladder", 1.0)
    exit: str = "close"
    disaster: bool = False
    fill: str = "next_open"
    exits: str = "position"        # "position": one stop for the whole position; "tranche": each tranche its own
    disaster_r: float = 1.0        # disaster GTT distance below the thesis stop, in R

    def settings(self, base: Settings) -> Settings:
        s = copy.deepcopy(base)
        if self.stop[0] == "pct":
            s.default_stop = self.stop[1] / 100
        if self.trail[0] == "ladder":
            s.trail = self.trail[1]
        else:
            s.ladder = []
        return s

    def describe(self) -> str:
        st = ":".join(f"{x:g}" if isinstance(x, float) else str(x) for x in self.stop)
        tr = ":".join(f"{x:g}" if isinstance(x, float) else str(x) for x in self.trail)
        dz = "" if self.disaster_r == 1.0 else f":{self.disaster_r:g}"
        ex = ("disaster" + dz) if self.exit == "disaster" else (self.exit + ("+disaster" + dz if self.disaster else ""))
        return f"tf={self.tf},stop={st},trail={tr},exit={ex},fill={self.fill},exits={self.exits}"


def parse_spec(text: str, default_tf: str = "weekly", key: str = "custom", name: str | None = None) -> Spec:
    parts = dict(p.split("=", 1) for p in text.replace(" ", "").split(",") if "=" in p)
    tf = parts.get("tf", default_tf)
    if tf not in ("daily", "weekly"):
        raise ValueError(f"tf must be daily or weekly, not {tf}")
    st = parts.get("stop", "pct:10").split(":")
    if st[0] in ("pct", "atr", "low"):
        stop = (st[0], float(st[1]) if len(st) > 1 else {"pct": 10.0, "atr": 2.0, "low": 20.0}[st[0]])
    elif st[0] in ("swing", "breakout", "base", "gap"):
        stop = (st[0],)
    else:
        raise ValueError(f"unknown stop method {st[0]}")
    tr = parts.get("trail", "ladder:1").split(":")
    if tr[0] == "none":
        trail = ("none",)
    elif tr[0] in ("ladder", "atr"):
        trail = (tr[0], float(tr[1]) if len(tr) > 1 else (1.0 if tr[0] == "ladder" else 3.0))
    else:
        raise ValueError(f"unknown trail {tr[0]}")
    ex = parts.get("exit", "close")
    disaster_r = 1.0
    if "disaster:" in ex:
        ex, dz = ex.rsplit(":", 1)
        disaster_r = float(dz)
    disaster = ex.endswith("+disaster") or ex == "disaster"
    ex = ex.replace("+disaster", "")
    if ex not in ("close", "close2", "intraday", "disaster"):
        raise ValueError(f"unknown exit {ex}")
    fill = parts.get("fill", "next_open")
    if fill not in ("next_open", "close"):
        raise ValueError(f"fill must be next_open or close")
    exits = parts.get("exits", "position")
    if exits not in ("position", "tranche"):
        raise ValueError("exits must be position or tranche")
    return Spec(key=key, name=name or text, tf=tf, stop=stop, trail=trail, exit=ex, disaster=disaster, fill=fill,
                exits=exits, disaster_r=disaster_r)


def _v(key, name, text, tf):
    return parse_spec(text, tf, key, name)


DAILY = [
    _v("d-current", "Current rules", "stop=pct:10,trail=ladder:1,exit=close", "daily"),
    _v("d-ladder2", "Wider ladder (2R)", "stop=pct:10,trail=ladder:2,exit=close", "daily"),
    _v("d-pct15", "Default stop 15%", "stop=pct:15,trail=ladder:1,exit=close", "daily"),
    _v("d-noladder", "No ladder", "stop=pct:10,trail=none,exit=close", "daily"),
    _v("d-intraday", "Intraday (GTT-like)", "stop=pct:10,trail=ladder:1,exit=intraday", "daily"),
    _v("d-atr2", "ATR 2×", "stop=atr:2,trail=ladder:1,exit=close", "daily"),
    _v("d-atr2.5", "ATR 2.5×", "stop=atr:2.5,trail=ladder:1,exit=close", "daily"),
    _v("d-atr3", "ATR 3×", "stop=atr:3,trail=ladder:1,exit=close", "daily"),
    _v("d-swing", "Swing low", "stop=swing,trail=ladder:1,exit=close", "daily"),
    _v("d-breakout", "Breakout level", "stop=breakout,trail=ladder:1,exit=close", "daily"),
    _v("d-base", "Base low (exp.)", "stop=base,trail=ladder:1,exit=close", "daily"),
    _v("d-gap", "Gap (exp.)", "stop=gap,trail=ladder:1,exit=close", "daily"),
    _v("d-low20", "20-day low", "stop=low:20,trail=ladder:1,exit=close", "daily"),
    _v("d-twolayer", "Two-layer", "stop=atr:2.5,trail=ladder:1,exit=close+disaster", "daily"),
    _v("d-disaster", "Disaster GTT only", "stop=atr:2.5,trail=ladder:1,exit=disaster", "daily"),
    _v("d-swing2l", "Swing low + two-layer", "stop=swing,trail=ladder:1,exit=close+disaster", "daily"),
    _v("d-atrtrail", "ATR trail", "stop=atr:2.5,trail=atr:3,exit=close+disaster", "daily"),
    _v("d-close2", "Two daily closes", "stop=atr:2.5,trail=ladder:1,exit=close2+disaster", "daily"),
    _v("d-tranche", "Exit by tranche", "stop=atr:2.5,trail=ladder:1,exit=close,exits=tranche", "daily"),
]
WEEKLY = [
    _v("w-baseline", "Daily baseline", "stop=pct:10,trail=ladder:1,exit=close", "daily"),
    _v("w-current", "Weekly current", "stop=pct:10,trail=ladder:1,exit=close", "weekly"),
    _v("w-pct15", "Weekly 15%", "stop=pct:15,trail=ladder:1,exit=close", "weekly"),
    _v("w-atr1.5", "Weekly ATR 1.5×", "stop=atr:1.5,trail=ladder:1,exit=close", "weekly"),
    _v("w-atr2", "Weekly ATR 2×", "stop=atr:2,trail=ladder:1,exit=close", "weekly"),
    _v("w-atr2.5", "Weekly ATR 2.5×", "stop=atr:2.5,trail=ladder:1,exit=close", "weekly"),
    _v("w-swing", "Swing low", "stop=swing,trail=ladder:1,exit=close", "weekly"),
    _v("w-breakout", "Breakout level", "stop=breakout,trail=ladder:1,exit=close", "weekly"),
    _v("w-base", "Base low (exp.)", "stop=base,trail=ladder:1,exit=close", "weekly"),
    _v("w-gap", "Gap (exp.)", "stop=gap,trail=ladder:1,exit=close", "weekly"),
    _v("w-low20", "20-week low", "stop=low:20,trail=ladder:1,exit=close", "weekly"),
    _v("w-twolayer", "Two-layer", "stop=atr:2,trail=ladder:1,exit=close+disaster", "weekly"),
    _v("w-disaster", "Disaster GTT only", "stop=atr:2,trail=ladder:1,exit=disaster", "weekly"),
    _v("w-swing2l", "Swing low + two-layer", "stop=swing,trail=ladder:1,exit=close+disaster", "weekly"),
    _v("w-atrtrail", "Weekly ATR trail", "stop=atr:2,trail=atr:2.5,exit=close+disaster", "weekly"),
    _v("w-close2", "Two weekly closes", "stop=atr:2,trail=ladder:1,exit=close2+disaster", "weekly"),
    _v("w-twolayer.5", "Two-layer, GTT 0.5R", "stop=atr:2,trail=ladder:1,exit=close+disaster:0.5", "weekly"),
    _v("w-tranche", "Exit by tranche", "stop=atr:2,trail=ladder:1,exit=close,exits=tranche", "weekly"),
    _v("w-tranche2", "By tranche, two closes", "stop=atr:2,trail=ladder:1,exit=close2+disaster,exits=tranche", "weekly"),
    _v("w-tranche2l", "By tranche, GTT 0.5R", "stop=atr:2,trail=ladder:1,exit=close+disaster:0.5,exits=tranche", "weekly"),
]
SETS = {"daily": DAILY, "weekly": WEEKLY}
BASELINE = {"daily": "d-current", "weekly": "w-baseline"}


@dataclass
class Event:
    date: str
    kind: str          # buy, sell, stop (thesis), disaster (GTT), ignored-sell
    qty: float
    price: float
    note: str = ""
    whipsaw: bool = False


@dataclass
class Outcome:
    pnl: float = 0.0
    r: Optional[float] = None
    stops: int = 0
    whipsaws: int = 0
    held_qty: float = 0.0
    events: list[Event] = field(default_factory=list)
    daily: list[tuple] = field(default_factory=list)          # (date, close, active stop, qty held)
    initial: list[tuple] = field(default_factory=list)        # (buy date, price, stop, how it was set)


@dataclass
class PositionReplay:
    key: str
    symbol: str
    planned_risk: float
    actual: Outcome
    variants: dict[str, Outcome]
    first: str = ""
    last: str = ""


@dataclass
class Excluded:
    key: str
    symbol: str
    reason: str


# ---------- initial stops ----------

def initial_stop(spec: Spec, s: Settings, t: Trade, daily_rows: list[dict], weeks: list[dict]) -> tuple[float, str]:
    """The stop for a new buy without your chart stop, set from bars completed before the buy."""
    P = ind.PARAMS[spec.tf]
    d = t.trade_date.isoformat()
    bars = [b for b in weeks if b["key"] < ind.week_key(d)] if spec.tf == "weekly" else [r for r in daily_rows if r["date"] < d]
    buy, m = t.price, spec.stop[0]
    unit = "week" if spec.tf == "weekly" else "day"

    def by_atr(k):
        a = ind.atr(bars)
        return (buy - k * a, f"ATR×{k:g} ({unit}, ATR ₹{a:,.2f})") if a and buy - k * a > 0 else None

    if m == "pct":
        return buy * (1 - spec.stop[1] / 100), f"{spec.stop[1]:g}%"
    if m == "atr":
        r = by_atr(spec.stop[1])
        return r if r else (buy * (1 - s.default_stop), f"{s.default_stop:.0%} (not enough history for ATR)")
    level = {"swing": lambda: ind.swing_low(bars, buy, P["swing_lookback"], P["swing_side"]),
             "breakout": lambda: ind.breakout_level(bars, buy, P["breakout_lookback"], P["breakout_within"]),
             "base": lambda: ind.base_low(bars, buy, P["base_windows"], P["base_range"]),
             "gap": lambda: ind.gap_level(bars, buy, P["gap_lookback"]),
             "low": lambda: ind.lowest_low(bars, buy, int(spec.stop[1]))}[m]()
    label = m if m != "low" else f"{int(spec.stop[1])}-{unit} low"
    if level is not None:
        a = ind.atr(bars)
        dist = buy - level
        if dist / buy > MAX_CHART_DIST or (a and dist > MAX_CHART_ATR * a):
            r = by_atr(P["fallback_atr"])
            if r:
                return r[0], f"{label} ₹{level:,.2f} too far ({dist / buy:.0%}) → {r[1]}"
        else:
            return level, label
    r = by_atr(P["fallback_atr"])
    if r:
        return r[0], f"no {m} level → {r[1]}"
    return buy * (1 - s.default_stop), f"no {m} level, no ATR → {s.default_stop:.0%}"


# ---------- one variant over one position ----------

def simulate(spec: Spec, key: str, symbol: str, trades: list[Trade], rows: list[dict], start: str,
             base: Settings, stops: dict) -> Outcome:
    if spec.exits == "tranche":
        return simulate_tranches(spec, key, symbol, trades, rows, start, base, stops)
    s = spec.settings(base)
    weeks = ind.weekly_bars(rows)
    days = [r for r in rows if r["date"] >= start]
    week_end = {b["end"] for b in weeks}
    by_day: dict[str, list[Trade]] = {}
    for t in trades:
        d = t.trade_date.isoformat()
        by_day.setdefault(next((x["date"] for x in days if x["date"] >= d), days[-1]["date"]), []).append(t)

    out = Outcome()
    tranches: list[Tranche] = []
    realized, ignore_qty = 0.0, 0.0
    peak = active = prev = disaster = None
    pending: Optional[str] = None
    below = 0

    def lg():
        return Ledger(key=key, symbol=symbol, tranches=tranches)

    def close_all(d, price, kind, note):
        nonlocal tranches, realized, ignore_qty, peak, active, prev, disaster, below
        held = sum(t.held for t in tranches)
        realized += sum(t.held * (price - t.trade.price) for t in tranches)
        ignore_qty += held
        out.events.append(Event(d, kind, held, price, note))
        out.stops += 1
        tranches, peak, active, prev, disaster, below = [], None, None, None, None, 0

    def set_stop(final, r1):
        nonlocal active, prev, disaster
        active = prev = final if prev is None else max(prev, final)
        disaster = active - spec.disaster_r * r1 if spec.disaster and r1 and r1 > 0 else None

    for p in days:
        d, opn, low, close = p["date"], p.get("open") or p["close"], p.get("low") or p["close"], p["close"]
        # 1. a close-based exit decided at the last check is sold at today's open
        if pending and tranches:
            close_all(d, opn, "stop", pending)
        pending = None
        # 2. intraday: the disaster GTT (any day), or the intraday thesis stop
        if tranches:
            if spec.exit == "intraday" and active is not None and low <= active:
                close_all(d, min(opn, active), "stop", f"intraday stop ₹{active:,.2f}")
            elif disaster is not None and low <= disaster:
                close_all(d, min(opn, disaster), "disaster", f"disaster GTT ₹{disaster:,.2f}")
        # 3. your real trades that day
        changed = False
        for t in sorted(by_day.get(d, []), key=lambda x: x.sort_key):
            if t.side == "buy":
                if not tranches:
                    peak, prev, below = t.price, None, 0
                own = stops.get(t.trade_id) if t.trade_id else None
                if own is not None:
                    stop, how = own, "your chart stop"
                else:
                    stop, how = initial_stop(spec, s, t, rows, weeks)
                tranches.append(Tranche(trade=t, stop=stop, stop_source="own" if own is not None else "default", held=t.qty))
                out.initial.append((d, t.price, stop, how))
                out.events.append(Event(d, "buy", t.qty, t.price))
            else:
                left = t.qty
                skip = min(ignore_qty, left)
                if skip:
                    ignore_qty -= skip; left -= skip
                    out.events.append(Event(d, "ignored-sell", skip, t.price, "already sold by the rules"))
                for tr in tranches:
                    if left <= 0:
                        break
                    take = min(tr.held, left)
                    if take > 0:
                        tr.held -= take; left -= take
                        realized += take * (t.price - tr.trade.price)
                if t.qty - skip > 0:
                    out.events.append(Event(d, "sell", t.qty - skip, t.price))
                tranches = [x for x in tranches if x.held > 0]
                if not tranches:
                    peak = active = prev = disaster = None
            changed = True
        if changed and tranches:                       # protection from the buy day, before the next check
            v = evaluate(lg(), s, None, None, prev)
            set_stop(v.final, v.r1)
        # 4. the check: every day (daily) or the week's last day (weekly)
        if tranches and (spec.tf == "daily" or d in week_end):
            if spec.exit in ("close", "close2") and active is not None:
                below = below + 1 if close <= active else 0
                if below >= (2 if spec.exit == "close2" else 1):
                    note = f"{'two closes' if spec.exit == 'close2' else 'close'} ≤ stop ₹{active:,.2f}"
                    if spec.fill == "close":
                        close_all(d, close, "stop", note)
                    else:
                        pending = note
            if tranches and not pending:
                peak = max(peak or close, close)
                v = evaluate(lg(), s, close, peak, prev)
                final = v.final
                if spec.trail[0] == "atr":
                    bars = [b for b in weeks if b["end"] <= d] if spec.tf == "weekly" else [r for r in rows if r["date"] <= d]
                    a = ind.atr(bars)
                    if a:
                        final = max(final, peak - spec.trail[1] * a)
                set_stop(final, v.r1)
        out.daily.append((d, close, active if tranches else None, sum(t.held for t in tranches)))

    last = days[-1]["close"]
    out.pnl = realized + sum(t.held * (last - t.trade.price) for t in tranches)
    out.held_qty = sum(t.held for t in tranches)
    _whipsaws(spec, out, days, week_end)
    return out


def _whipsaws(spec, out, days, week_end):
    """After a rule exit, a close back above the exit price within the next few checks."""
    checks = [(p["date"], p["close"]) for p in days if spec.tf == "daily" or p["date"] in week_end]
    n = ind.PARAMS[spec.tf]["whipsaw_bars"]
    for e in out.events:
        if e.kind in ("stop", "disaster"):
            after = [c for dd, c in checks if dd > e.date][:n]
            e.whipsaw = any(c > e.price for c in after)
            out.whipsaws += e.whipsaw


def simulate_tranches(spec: Spec, key: str, symbol: str, trades: list[Trade], rows: list[dict], start: str,
                      base: Settings, stops: dict) -> Outcome:
    """Exit by tranche: each tranche keeps its own stop (initial stop, its own ladder or ATR trail from its own
    peak, never moving down). When the price breaks a tranche's stop, only that tranche's shares are sold."""
    from .rules import ladder_lock
    s = spec.settings(base)
    weeks = ind.weekly_bars(rows)
    days = [r for r in rows if r["date"] >= start]
    week_end = {b["end"] for b in weeks}
    by_day: dict[str, list[Trade]] = {}
    for t in trades:
        d = t.trade_date.isoformat()
        by_day.setdefault(next((x["date"] for x in days if x["date"] >= d), days[-1]["date"]), []).append(t)
    out = Outcome()
    book: list[dict] = []        # {tr: Tranche, peak, stop, below, pending}
    realized, ignore_qty = 0.0, 0.0

    def sell(items, d, price, kind, note):
        nonlocal realized, ignore_qty, book
        q = sum(x["tr"].held for x in items)
        if q <= 0:
            return
        realized += sum(x["tr"].held * (price - x["tr"].trade.price) for x in items)
        ignore_qty += q
        out.events.append(Event(d, kind, q, price, note))
        out.stops += 1
        book = [x for x in book if x not in items]

    for p in days:
        d, opn, low, close = p["date"], p.get("open") or p["close"], p.get("low") or p["close"], p["close"]
        due = [x for x in book if x["pending"]]
        if due:
            sell(due, d, opn, "stop", "; ".join(sorted({x["pending"] for x in due})))
        for x in book:
            x["pending"] = None
        hit = [x for x in book if spec.exit == "intraday" and low <= x["stop"]]
        if hit:
            sell(hit, d, min(opn, max(x["stop"] for x in hit)), "stop", "intraday tranche stop")
        if spec.disaster:
            hit = [x for x in book if low <= x["stop"] - spec.disaster_r * x["tr"].r1]
            if hit:
                lvl = max(x["stop"] - spec.disaster_r * x["tr"].r1 for x in hit)
                sell(hit, d, min(opn, lvl), "disaster", f"disaster GTT ₹{lvl:,.2f}")
        for t in sorted(by_day.get(d, []), key=lambda x: x.sort_key):
            if t.side == "buy":
                own = stops.get(t.trade_id) if t.trade_id else None
                stop, how = (own, "your chart stop") if own is not None else initial_stop(spec, s, t, rows, weeks)
                tr = Tranche(trade=t, stop=stop, stop_source="own" if own is not None else "default", held=t.qty)
                book.append({"tr": tr, "peak": t.price, "stop": stop, "below": 0, "pending": None})
                out.initial.append((d, t.price, stop, how))
                out.events.append(Event(d, "buy", t.qty, t.price))
            else:
                left = t.qty
                skip = min(ignore_qty, left)
                if skip:
                    ignore_qty -= skip; left -= skip
                    out.events.append(Event(d, "ignored-sell", skip, t.price, "already sold by the rules"))
                for x in book:
                    if left <= 0:
                        break
                    take = min(x["tr"].held, left)
                    if take > 0:
                        x["tr"].held -= take; left -= take
                        realized += take * (t.price - x["tr"].trade.price)
                if t.qty - skip > 0:
                    out.events.append(Event(d, "sell", t.qty - skip, t.price))
                book = [x for x in book if x["tr"].held > 0]
        if book and (spec.tf == "daily" or d in week_end):
            if spec.exit in ("close", "close2"):
                for x in book:
                    x["below"] = x["below"] + 1 if close <= x["stop"] else 0
                    if x["below"] >= (2 if spec.exit == "close2" else 1):
                        x["pending"] = f"tranche of {x['tr'].trade.trade_date} @ ₹{x['tr'].price:,.2f}: stop ₹{x['stop']:,.2f}"
                if spec.fill == "close":
                    due = [x for x in book if x["pending"]]
                    if due:
                        sell(due, d, close, "stop", "; ".join(x["pending"] for x in due))
            bars = None
            for x in book:
                if x["pending"]:
                    continue
                x["peak"] = max(x["peak"], close)
                r1 = x["tr"].r1
                new = x["stop"]
                if spec.trail[0] == "ladder" and r1 > 0:
                    new = max(new, x["tr"].price + ladder_lock((x["peak"] - x["tr"].price) / r1, s) * r1)
                elif spec.trail[0] == "atr":
                    if bars is None:
                        bars = [b for b in weeks if b["end"] <= d] if spec.tf == "weekly" else [r for r in rows if r["date"] <= d]
                    a = ind.atr(bars)
                    if a:
                        new = max(new, x["peak"] - spec.trail[1] * a)
                x["stop"] = new
        out.daily.append((d, close, max((x["stop"] for x in book), default=None), sum(x["tr"].held for x in book)))

    last = days[-1]["close"]
    out.pnl = realized + sum(x["tr"].held * (last - x["tr"].price) for x in book)
    out.held_qty = sum(x["tr"].held for x in book)
    _whipsaws(spec, out, days, week_end)
    return out


# ---------- all positions ----------

def replay(trades: list[Trade], price_rows_for, base: Settings, stops: dict | None = None, mode: str = "weekly",
           variants: list[Spec] | None = None, only: str | None = None):
    """price_rows_for(isin, since) -> daily rows {date, open, high, low, close} in date order."""
    stops = stops or {}
    variants = variants or SETS[mode]
    ledgers = build_ledgers(trades, base, stops)
    results, excluded = [], []
    for key, lg in ledgers.items():
        if only and only.upper() not in (lg.symbol.upper(), key.upper()):
            continue
        ts = sorted([t.trade for t in lg.tranches] + [t for t in trades if t.key == key and t.side == "sell"],
                    key=lambda x: x.sort_key)
        first = min(t.trade_date for t in ts)
        rows = price_rows_for(key, (first - __import__("datetime").timedelta(days=HISTORY_DAYS)).isoformat())
        days = [r for r in rows if r["date"] >= first.isoformat()]
        if not days:
            excluded.append(Excluded(key, lg.symbol, "no NSE price history (backfill, or the stock isn't EQ/BE/BZ)"))
            continue
        if (_date.fromisoformat(days[0]["date"]) - first).days > MAX_START_GAP_DAYS:
            excluded.append(Excluded(key, lg.symbol, f"price history starts {days[0]['date']}, after the first buy {first}"))
            continue
        drop = next((days[i]["date"] for i in range(1, len(days))
                     if days[i - 1]["close"] and days[i]["close"] < SPLIT_DROP * days[i - 1]["close"]), None)
        if drop:
            excluded.append(Excluded(key, lg.symbol, f"split/bonus-like drop on {drop}"))
            continue
        odd = None
        for t in lg.tranches:
            d = next((r for r in days if r["date"] >= t.trade.trade_date.isoformat()), None)
            if d and abs(t.trade.price / d["close"] - 1) > MAX_FILL_GAP:
                odd = f"buy at ₹{t.trade.price:,.2f} on {t.trade.trade_date} but NSE close ₹{d['close']:,.2f}: check symbol/ISIN"
                break
        if odd:
            excluded.append(Excluded(key, lg.symbol, odd))
            continue
        planned = sum(t.trade.qty * t.r1 for t in lg.tranches)
        last = days[-1]["close"]
        act = Outcome(pnl=lg.realized + sum(t.held * (last - t.price) for t in lg.tranches),
                      held_qty=sum(t.held for t in lg.tranches))
        act.r = act.pnl / planned if planned > 0 else None
        outs = {}
        for v in variants:
            o = simulate(v, key, lg.symbol, ts, rows, first.isoformat(), base, stops)
            o.r = o.pnl / planned if planned > 0 else None      # one yardstick for every variant
            outs[v.key] = o
        results.append(PositionReplay(key, lg.symbol, planned, act, outs, first.isoformat(), days[-1]["date"]))
    return results, excluded


def summarise(results: list[PositionReplay], variants: list[Spec], baseline: str | None = None) -> list[dict]:
    rows = []
    for v in variants:
        outs = [r.variants[v.key] for r in results]
        rs = [o.r for o in outs if o.r is not None]
        beats = sum(1 for r in results if baseline and r.variants[v.key].r is not None
                    and r.variants[baseline].r is not None and r.variants[v.key].r > r.variants[baseline].r + 1e-9)
        rows.append({"key": v.key, "name": v.name, "spec": v.describe(),
                     "avg_r": sum(rs) / len(rs) if rs else None, "total_pnl": sum(o.pnl for o in outs),
                     "stops": sum(o.stops for o in outs), "whipsaws": sum(o.whipsaws for o in outs),
                     "worst_r": min(rs) if rs else None, "beats_baseline": beats, "positions": len(outs)})
    rows.sort(key=lambda x: -(x["avg_r"] if x["avg_r"] is not None else -1e9))
    return rows


def actual_summary(results: list[PositionReplay]) -> dict:
    rs = [r.actual.r for r in results if r.actual.r is not None]
    return {"avg_r": sum(rs) / len(rs) if rs else None, "total_pnl": sum(r.actual.pnl for r in results),
            "worst_r": min(rs) if rs else None}
