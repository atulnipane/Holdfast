"""Plain data objects shared by the importer, ledger and rules."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional


@dataclass
class Settings:
    capital: float = 500_000.0          # invested capital, ₹
    risk_per_stock: float = 0.01        # max loss vs cost per stock, fraction of capital
    heat_cap: float = 0.05              # max total loss vs cost if every stop hits
    default_stop: float = 0.10          # initial stop % below buy when none is given
    cost_buffer: float = 0.0015         # lifts breakeven to cover charges
    ladder: list[tuple[float, float]] = field(default_factory=lambda: [(1.0, 0.0), (2.0, 1.0), (3.0, 2.0)])
    trail: float = 1.0                  # beyond the last ladder step, trail this many R below peak
    limit_buffer: float = 0.02          # GTT limit price this far below the trigger, so a fast fall still fills
    price_series: list[str] = field(default_factory=lambda: ["EQ", "BE", "BZ"])  # NSE series kept in prices.db
    # Stage 2.X decisions
    stop_method: str = "atr"            # default initial stop for buys without a chart stop: "atr" or "pct"
    atr_k: float = 2.0                  # weekly ATR multiple (falls back to default_stop % without enough history)
    exit_closes: int = 2                # weekly closes below the thesis stop before selling (on Monday)
    disaster_r: float = 1.0             # the GTT sits this many R below the thesis stop

    @property
    def stock_budget(self) -> float:
        return self.capital * self.risk_per_stock

    @property
    def heat_budget(self) -> float:
        return self.capital * self.heat_cap


@dataclass
class Trade:
    symbol: str
    isin: str
    trade_date: date
    side: str                     # "buy" or "sell"
    qty: float
    price: float
    exchange: str = ""
    segment: str = ""
    series: str = ""
    trade_id: str = ""
    order_id: str = ""
    exec_time: Optional[datetime] = None
    seq: int = 0                  # original row order, used as a tie-breaker

    @property
    def key(self) -> str:
        """Positions are tracked by ISIN, so series/symbol changes stay one position."""
        return self.isin or self.symbol

    @property
    def sort_key(self):
        when = self.exec_time or datetime.combine(self.trade_date, datetime.min.time())
        return (when, self.seq)


@dataclass
class Tranche:
    trade: Trade
    stop: float
    stop_source: str              # "own" or "default"
    held: float
    sold: float = 0.0
    sell_value: float = 0.0
    how: str = ""                 # how the stop was set, e.g. "ATR×2 (week)" or "10%"

    @property
    def price(self) -> float:
        return self.trade.price

    @property
    def r1(self) -> float:
        """Risk per share: buy price minus initial stop."""
        return self.trade.price - self.stop

    @property
    def realized(self) -> float:
        return self.sell_value - self.sold * self.trade.price

    @property
    def realized_r(self) -> Optional[float]:
        if self.sold <= 0 or self.r1 <= 0:
            return None
        return self.realized / (self.sold * self.r1)


@dataclass
class Ledger:
    key: str
    symbol: str                   # latest symbol seen for this ISIN
    tranches: list[Tranche] = field(default_factory=list)
    oversold: float = 0.0         # sell quantity with no earlier buy to match

    @property
    def held(self) -> list[Tranche]:
        return [t for t in self.tranches if t.held > 0]

    @property
    def realized(self) -> float:
        return sum(t.realized for t in self.tranches)
