from datetime import date, datetime, timedelta

from risk_engine.models import Settings, Trade

_base = datetime(2026, 1, 1, 9, 30)


def trades(*rows):
    """rows: (symbol, side, qty, price[, trade_id]) in time order."""
    out = []
    for i, r in enumerate(rows):
        sym, side, qty, price = r[:4]
        tid = r[4] if len(r) > 4 else f"T{i}"
        t = _base + timedelta(days=i)
        out.append(Trade(symbol=sym, isin="", trade_date=t.date(), side=side, qty=qty, price=price, trade_id=tid, exec_time=t, seq=i))
    return out


def settings(**kw):
    return Settings(**kw)
