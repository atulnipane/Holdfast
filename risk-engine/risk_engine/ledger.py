"""Build per-position ledgers: tranches with their stops, sells matched first-in, first-out."""
from __future__ import annotations

from .models import Ledger, Settings, Trade, Tranche


def build_ledgers(trades: list[Trade], settings: Settings, stops: dict[str, float] | None = None,
                  default_stop=None) -> dict[str, Ledger]:
    """
    Trades are processed in time order. A buy opens a tranche; a sell consumes the oldest
    tranches still held (first-in, first-out), the way demat sales work. A sell only consumes
    buys that happened before it.

    `stops` maps a trade ID to its initial (chart) stop; other buys get `default_stop(trade) -> (stop, how)`
    when given, otherwise the default % stop.
    """
    stops = stops or {}
    ledgers: dict[str, Ledger] = {}
    for t in sorted(trades, key=lambda x: x.sort_key):
        lg = ledgers.setdefault(t.key, Ledger(key=t.key, symbol=t.symbol))
        lg.symbol = t.symbol  # keep the latest symbol (series may change, e.g. -BE)
        if t.side == "buy":
            own = stops.get(t.trade_id) if t.trade_id else None
            if own is not None:
                stop, how = own, "your chart stop"
            elif default_stop is not None:
                stop, how = default_stop(t)
            else:
                stop, how = t.price * (1 - settings.default_stop), f"{settings.default_stop:.0%}"
            lg.tranches.append(Tranche(trade=t, stop=stop, stop_source="own" if own is not None else "default",
                                       held=t.qty, how=how))
        else:
            left = t.qty
            for tr in lg.tranches:
                if left <= 0:
                    break
                take = min(tr.held, left)
                if take > 0:
                    tr.held -= take
                    tr.sold += take
                    tr.sell_value += take * t.price
                    left -= take
            if left > 1e-9:
                lg.oversold += left
    return ledgers
