"""Corporate-action adjustment (bonus and split), applied when data is *read*, never to stored data.

Everything is expressed in today's share basis, the way a charting package back-adjusts history:
for a date before an ex-date, prices (and stops) are divided by the action's multiplier and quantities
multiplied by it. A bonus 1:1 (multiplier 2) turns a pre-ex buy of 100 @ ₹200 into 200 @ ₹100.

Rules that keep this safe
- Only actions whose ex-date has passed are applied; an upcoming ex-date changes nothing.
- A trade on the ex-date itself is already ex: not adjusted (the factor counts ex-dates strictly after it).
- Prices, trade prices and quantities, per-trade stops and the remembered thesis stop move together,
  so R multiples are identical before and after adjustment.
- Dividends and rights are ignored (no share-count change here).
- Kite's own quantities and prices are already in today's basis and are never adjusted.
"""
from __future__ import annotations

from dataclasses import replace

from .models import Trade
from .nse import share_multiplier

PRICE_FIELDS = ("open", "high", "low", "close")


def effective(actions: list[dict], as_of: str) -> list[dict]:
    """Bonus/split actions already in effect on `as_of` (ISO date) that change the share count."""
    out = []
    for a in actions or []:
        if a.get("kind") in ("bonus", "split") and a.get("ex_date") and a["ex_date"] <= as_of:
            m = share_multiplier(a)
            if m and m != 1.0:
                out.append({**a, "multiplier": m})
    return sorted(out, key=lambda a: a["ex_date"])


def for_stock(actions: list[dict], isin: str = "", symbol: str = "") -> list[dict]:
    """Actions that belong to this stock: same ISIN when both sides have one, else same symbol."""
    return [a for a in actions if (isin and a.get("isin") and a["isin"] == isin)
            or (not (isin and a.get("isin")) and symbol and a.get("symbol") == symbol)]


def factor(acts: list[dict], on_date: str) -> float:
    """Product of the multipliers of every action whose ex-date is after `on_date` (1.0 when none)."""
    f = 1.0
    for a in acts:
        if a["ex_date"] > on_date[:10]:
            f *= a["multiplier"]
    return f


def adjust_rows(rows: list[dict], acts: list[dict]) -> list[dict]:
    """Price rows (each with 'date') in today's basis."""
    if not acts:
        return rows
    out = []
    for r in rows:
        f = factor(acts, r["date"])
        out.append(r if f == 1.0 else {**r, **{k: r[k] / f for k in PRICE_FIELDS if r.get(k) is not None}})
    return out


def adjust_trade(t: Trade, acts: list[dict]) -> Trade:
    f = factor(acts, t.trade_date.isoformat())
    return t if f == 1.0 else replace(t, qty=t.qty * f, price=t.price / f)


def adjust_stop(stop: float, trade_date: str, acts: list[dict]) -> float:
    return stop / factor(acts, trade_date)


def adjust_thesis(stop: float, updated: str | None, acts: list[dict]) -> float:
    """A remembered thesis stop was set in the share basis of the day it was written."""
    return stop if not updated else stop / factor(acts, updated)
