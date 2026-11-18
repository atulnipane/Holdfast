"""The risk rules: one final stop per position, breakevens, heat, sizing and the journal."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .models import Ledger, Settings


def ladder_lock(peak_r: float, s: Settings) -> float:
    """R level the stop is locked at, given the best R the position has reached."""
    steps = sorted(s.ladder)
    lock = -1.0
    for trigger, locked in steps:
        if peak_r >= trigger:
            lock = max(lock, locked)
    if steps and peak_r >= steps[-1][0]:
        lock = max(lock, peak_r - s.trail)
    return lock


@dataclass
class Candidate:
    rule: str
    stop: Optional[float]
    note: str = ""


@dataclass
class PositionView:
    key: str
    symbol: str
    qty: float = 0.0
    avg: Optional[float] = None
    planned_risk: float = 0.0
    r1: Optional[float] = None
    price: Optional[float] = None
    current_r: Optional[float] = None
    peak_r: Optional[float] = None
    highest_tranche_stop: Optional[float] = None
    ladder_lock_r: Optional[float] = None
    ladder_stop: Optional[float] = None
    budget_floor: Optional[float] = None
    weighted_stop: Optional[float] = None       # comparison only, never used
    previous_stop: Optional[float] = None
    override: Optional[float] = None
    suggested: Optional[float] = None
    final: Optional[float] = None
    source: str = ""
    booked: float = 0.0
    breakeven_held: Optional[float] = None
    breakeven_trade: Optional[float] = None
    breakeven_status: str = ""
    locked_r: Optional[float] = None
    pnl_if_stopped: Optional[float] = None
    loss_vs_cost: float = 0.0
    risk_pct: float = 0.0
    open_pnl: Optional[float] = None
    give_back: Optional[float] = None
    checks: list[str] = field(default_factory=list)


def evaluate(lg: Ledger, s: Settings, price: float | None = None, high: float | None = None,
             previous_stop: float | None = None, override: float | None = None, extra_booked: float = 0.0,
             price_in_peak: bool = True) -> PositionView:
    v = PositionView(key=lg.key, symbol=lg.symbol, price=price, previous_stop=previous_stop, override=override)
    v.booked = lg.realized + extra_booked
    if lg.oversold > 0:
        v.checks.append(f"Sells exceed earlier buys by {lg.oversold:g} shares (missing history?)")
    held = lg.held
    if not held:
        v.checks.append("Fully sold")
        return v

    v.qty = sum(t.held for t in held)
    cost = sum(t.held * t.price for t in held)
    v.planned_risk = sum(t.held * t.r1 for t in held)
    v.avg = cost / v.qty
    v.r1 = v.planned_risk / v.qty
    v.weighted_stop = v.avg - v.r1
    v.highest_tranche_stop = max(t.stop for t in held)
    v.budget_floor = v.avg - s.stock_budget / v.qty
    if any(t.r1 <= 0 for t in held):
        v.checks.append("A tranche's stop is at or above its buy price")

    if price is not None and v.r1 > 0:
        v.current_r = (price - v.avg) / v.r1
        if price_in_peak or high is None:
            peak = max(price, high if high is not None else price)
        else:
            peak = high                 # weekly mode: today's price joins the peak only at the week's close
        v.peak_r = (peak - v.avg) / v.r1
        v.ladder_lock_r = ladder_lock(v.peak_r, s)
        v.ladder_stop = v.avg + v.ladder_lock_r * v.r1

    cands = [c for c in (v.highest_tranche_stop, v.ladder_stop, v.budget_floor, previous_stop) if c is not None]
    v.suggested = max(cands)
    if override is not None:
        v.final, v.source = override, "Your override"
    else:
        v.final = v.suggested
        if previous_stop is not None and abs(v.suggested - previous_stop) < 1e-9:
            v.source = "Previous stop (never moves down)"
        elif abs(v.suggested - v.highest_tranche_stop) < 1e-9:
            v.source = "Highest tranche stop"
        elif v.ladder_stop is not None and abs(v.suggested - v.ladder_stop) < 1e-9:
            v.source = "Profit-locking ladder"
        else:
            v.source = "Risk-budget floor"

    v.breakeven_held = v.avg * (1 + s.cost_buffer)
    v.breakeven_trade = (cost - v.booked) / v.qty * (1 + s.cost_buffer)
    if v.final >= v.breakeven_held:
        v.breakeven_status = "Above breakeven"
    elif v.final >= v.breakeven_trade:
        v.breakeven_status = "Above trade breakeven (booked profit)"
    else:
        v.breakeven_status = f"Below breakeven by ₹{min(v.breakeven_held, v.breakeven_trade) - v.final:,.2f}"

    v.locked_r = (v.final - v.avg) / v.r1 if v.r1 > 0 else None
    v.pnl_if_stopped = (v.final - v.avg) * v.qty
    v.loss_vs_cost = max(0.0, (v.avg - v.final) * v.qty)
    v.risk_pct = v.loss_vs_cost / s.capital if s.capital else 0.0
    if price is not None:
        v.open_pnl = (price - v.avg) * v.qty
        v.give_back = max(0.0, (price - v.final) * v.qty)
        if v.final >= price:
            v.checks.append("Final stop is at or above the current price")
    else:
        v.checks.append("Enter current price")
    if v.risk_pct > s.risk_per_stock + 1e-12:
        v.checks.append("Over the per-stock risk budget")
    return v


def candidates(v: PositionView) -> list[Candidate]:
    return [
        Candidate("Highest tranche stop", v.highest_tranche_stop, "strictest stop among held tranches"),
        Candidate("Profit-locking ladder", v.ladder_stop, f"lock {v.ladder_lock_r:+.2f}R" if v.ladder_lock_r is not None else "needs a price"),
        Candidate("Risk-budget floor", v.budget_floor, "loss vs cost within the per-stock budget"),
        Candidate("Previous stop", v.previous_stop, "stops never move down"),
        Candidate("Weighted average (comparison only)", v.weighted_stop, "never used for the final stop"),
    ]


def heat(views: list[PositionView], s: Settings) -> tuple[float, float]:
    total = sum(v.loss_vs_cost for v in views)
    return total, (total / s.capital if s.capital else 0.0)


@dataclass
class SizingResult:
    stop: float
    r1: float
    max_new_position: int
    max_add: int
    combined_qty: Optional[float] = None
    new_avg: Optional[float] = None
    combined_loss: Optional[float] = None
    combined_risk_pct: Optional[float] = None
    within_budget: Optional[bool] = None
    lowest_stop_in_budget: Optional[float] = None


def size(s: Settings, entry: float, stop: float | None = None, qty: float | None = None,
         existing_qty: float = 0.0, existing_avg: float = 0.0) -> SizingResult:
    """How many shares fit the per-stock budget, with the planned stop applied to the whole position."""
    stop = stop if stop is not None else entry * (1 - s.default_stop)
    r1 = entry - stop
    if r1 <= 0:
        raise ValueError("The stop must be below the planned buy price.")
    budget = s.stock_budget
    res = SizingResult(stop=stop, r1=r1, max_new_position=int(budget // r1),
                       max_add=max(0, int((budget - existing_qty * (existing_avg - stop)) // r1)))
    if qty:
        res.combined_qty = existing_qty + qty
        res.new_avg = (existing_qty * existing_avg + qty * entry) / res.combined_qty
        res.combined_loss = max(0.0, (res.new_avg - stop) * res.combined_qty)
        res.combined_risk_pct = res.combined_loss / s.capital
        res.within_budget = res.combined_risk_pct <= s.risk_per_stock + 1e-12
        res.lowest_stop_in_budget = max(0.0, (existing_qty * existing_avg + qty * entry - budget) / res.combined_qty)
    return res


@dataclass
class JournalStats:
    closed: int
    wins: int
    losses: int
    win_rate: Optional[float]
    avg_win: float
    avg_loss: float
    expectancy: Optional[float]
    realized: float


def journal(ledgers: list[Ledger]) -> JournalStats:
    rs = [t.realized_r for lg in ledgers for t in lg.tranches if t.realized_r is not None]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    wr = len(wins) / len(rs) if rs else None
    aw = sum(wins) / len(wins) if wins else 0.0
    al = sum(losses) / len(losses) if losses else 0.0
    return JournalStats(len(rs), len(wins), len(losses), wr, aw, al,
                        (wr * aw + (1 - wr) * al) if wr is not None else None,
                        sum(lg.realized for lg in ledgers))
