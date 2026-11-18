"""Bars and indicators for the replay: weekly bars from daily rows, ATR, and chart-based stop levels.

All functions take bars as dicts with open/high/low/close (and date/end for weekly bars), oldest first.
Every chart level is returned 1% below the level found, and only if it is below the buy price.
"""
from __future__ import annotations

from datetime import date

BUFFER = 0.01

# Lookbacks per timeframe (in bars: days or weeks)
PARAMS = {
    "daily": {"swing_lookback": 60, "swing_side": 3, "breakout_lookback": 50, "breakout_within": 0.05,
              "base_windows": (40, 20), "base_range": 0.12, "gap_lookback": 20, "fallback_atr": 2.5,
              "whipsaw_bars": 10},
    "weekly": {"swing_lookback": 26, "swing_side": 2, "breakout_lookback": 20, "breakout_within": 0.10,
               "base_windows": (12, 6), "base_range": 0.20, "gap_lookback": 12, "fallback_atr": 2.0,
               "whipsaw_bars": 2},
}


def week_key(d: str) -> tuple[int, int]:
    y, w, _ = date.fromisoformat(d).isocalendar()
    return (y, w)


def weekly_bars(rows: list[dict]) -> list[dict]:
    """Monday–Friday bars: open of the first day, high/low of the week, close of the last day, total volume."""
    out: list[dict] = []
    for r in rows:
        k = week_key(r["date"])
        if out and out[-1]["key"] == k:
            b = out[-1]
            b["high"] = max(b["high"], r.get("high") or r["close"])
            b["low"] = min(b["low"], r.get("low") or r["close"])
            b["close"], b["end"] = r["close"], r["date"]
            b["volume"] = (b["volume"] or 0) + (r.get("volume") or 0)
        else:
            out.append({"key": k, "date": r["date"], "end": r["date"], "open": r.get("open") or r["close"],
                        "high": r.get("high") or r["close"], "low": r.get("low") or r["close"], "close": r["close"],
                        "volume": r.get("volume") or 0})
    return out


def atr(bars: list[dict], n: int = 14) -> float | None:
    """Average true range of the last n bars (true range includes gaps from the previous close)."""
    if len(bars) < n + 1:
        return None
    trs = []
    for prev, b in zip(bars[-n - 1:-1], bars[-n:]):
        trs.append(max(b["high"] - b["low"], abs(b["high"] - prev["close"]), abs(b["low"] - prev["close"])))
    return sum(trs) / n


def _ok(level: float | None, buy: float) -> float | None:
    if level is None:
        return None
    stop = level * (1 - BUFFER)
    return stop if 0 < stop < buy else None


def swing_low(bars: list[dict], buy: float, lookback: int, side: int) -> float | None:
    """Most recent bar (within lookback) whose low is below the `side` bars on each side of it."""
    window = bars[-lookback:]
    for i in range(len(window) - 1 - side, side - 1, -1):
        low = window[i]["low"]
        if all(low < window[j]["low"] for j in range(i - side, i + side + 1) if j != i):
            s = _ok(low, buy)
            if s is not None:
                return s
    return None


def breakout_level(bars: list[dict], buy: float, lookback: int, within: float) -> float | None:
    """Highest close of the lookback bars, if the buy happened just above it (within `within`)."""
    window = bars[-lookback:]
    if not window:
        return None
    level = max(b["close"] for b in window)
    if level < buy <= level * (1 + within):
        return _ok(level, buy)
    return None


def base_low(bars: list[dict], buy: float, windows: tuple[int, int], max_range: float) -> float | None:
    """Bottom of the longest recent window (between the two sizes) that stayed within max_range high-to-low."""
    longest, shortest = windows
    for n in range(longest, shortest - 1, -1):
        if len(bars) < n:
            continue
        w = bars[-n:]
        hi, lo = max(b["high"] for b in w), min(b["low"] for b in w)
        if lo > 0 and hi / lo - 1 <= max_range:
            return _ok(lo, buy)
    return None


def gap_level(bars: list[dict], buy: float, lookback: int) -> float | None:
    """Most recent gap up (a bar's low above the previous bar's high): the top of the gap."""
    window = bars[-(lookback + 1):]
    for i in range(len(window) - 1, 0, -1):
        if window[i]["low"] > window[i - 1]["high"]:
            s = _ok(window[i - 1]["high"], buy)
            if s is not None:
                return s
    return None


def lowest_low(bars: list[dict], buy: float, n: int) -> float | None:
    window = bars[-n:]
    return _ok(min(b["low"] for b in window), buy) if window else None
