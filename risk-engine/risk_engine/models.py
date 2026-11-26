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
    # Stage 6 switches: everything is OFF until you turn it on, in order (capture, filings, analysis)
    capture_enabled: bool = False       # 6A: message log, article archive, daily snapshots, /why
    filings_enabled: bool = False       # 6B: NSE filings, results, calendar, corporate actions
    analysis_enabled: bool = False      # 6C: Gemini analyses (management view, promises, story check)
    adjust_corporate_actions: bool = False  # adjust prices, trades and stops for bonuses and splits (off until verified)
    # v0.8 (Stage 7) switches: each goes live off and is switched on after its check (decision Q23)
    card_enabled: bool = False          # /card and the first-Saturday report card
    sector_enabled: bool = False        # daily NSE index closes with the stop check; sector lines
    thesis_enabled: bool = False        # the thesis check (weekly in the synthesis, after each new result, on request)
    synthesis_enabled: bool = False     # the weekly synthesis (holdings and watchlist)
    # v0.10.0: core stocks (your portfolio outside Zerodha): research and analysis, no positions or stops
    core_enabled: bool = False          # core stocks in filings, AI analyses, synthesis, thesis check (marked 🏛)
    # Stage 6A numbers (decision register 6A): change from the Mac with `settings --set name=value`
    dedupe_minutes: int = 2             # the same message text within this many minutes is stored once
    reason_max_words: int = 100         # a longer reason is refused (you are asked to shorten it)
    prompt_days: int = 4                # the stop check asks about trades this many calendar days old or newer
    prompt_max: int = 4                 # at most this many reason prompts in one message
    article_timeout: int = 20           # seconds to wait for a news page
    article_pause: float = 1.0          # seconds between article downloads
    article_max_attempts: int = 3       # a download that fails for a temporary reason is retried this many times in total
    article_min_words: int = 50         # fewer words than this on a page means "no article text found"
    noreason_sold_days: int = 30        # /noreason also lists sales from this many days back (decision 6A-11b)
    journal_busy_seconds: int = 30      # a journal write waits this long for another writer before failing (v0.7.1)
    snapshot_cutoff: str = "16:15"      # Indian time: runs from here on make the day's snapshot final (decision O-2)
    # Stage 6C: Gemini on the free tier (decisions C3, R8, R9, Q17). Limits from your AI Studio table: model -> [RPM, RPD]
    ai_flash_models: list = field(default_factory=lambda: ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3-flash", "gemini-2.5-flash"])
    ai_lite_models: list = field(default_factory=lambda: ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"])
    ai_limits: dict = field(default_factory=lambda: {
        "gemini-3.5-flash-lite": [5, 500], "gemini-3.1-flash-lite": [15, 500], "gemini-3.8-flash": [5, 20],
        "gemini-3.6-flash": [5, 20], "gemini-3-flash": [5, 20], "gemini-2.5-flash": [5, 20], "gemini-2.5-flash-lite": [10, 20]})
    ai_doc_chars: int = 120000          # a document longer than this is read in parts, then combined
    ai_max_attempts: int = 3            # a job that fails this many times stops and is reported
    ai_max_temp_failures: int = 10      # a job back in the queue this often after temporary trouble only is cancelled (v0.7.2)
    ai_request_seconds: int = 200       # no Gemini request may take longer than this in total, connecting included (v0.8.1.1)
    story_check_enabled: bool = False   # off until the triggers are decided (Q18)
    ai_checks_enabled: bool = False     # v0.9: code checks of each finished analysis (AE1–AE3, decision V9-3)
    ai_mgmt_wait_days: int = 7          # a presentation without its transcript waits up to this many days before analysis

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
