"""v0.10.0: core stocks, your portfolio held outside Zerodha (decisions in docs/current/decision-register.md, v0.10.0).

Core stocks get the research and analysis of a holding (filings, results, AI analyses, the weekly synthesis, sector
context, the thesis check) but no positions, stops, GTTs, heat or sizing: the system cannot see that portfolio.
n8n sends the Stock Names rows with status `core` or stock_type `core` with each filings fetch; the last list is kept.
A stock held in Zerodha is always satellite (answer 3), so it is never core even if the sheet says so.
Everything here returns nothing while the switch `core_enabled` is off.
"""
from __future__ import annotations

META = "core"


def clean(symbols) -> list[str]:
    return sorted({str(s).strip().upper() for s in (symbols or []) if str(s or "").strip()})


def remember(journal, symbols) -> list[str]:
    """Keep the list n8n sent (an empty list clears it: you removed every core row)."""
    out = clean(symbols)
    journal.set_meta(META, out)
    return out


def core_list(store, journal) -> list[str]:
    """Core stocks now: the remembered list minus anything held in Zerodha. Empty while the switch is off."""
    if journal is None or not store.settings().core_enabled:
        return []
    from .filings import holdings_symbols
    held = set(holdings_symbols(store))
    return [s for s in clean(journal.get_meta(META, [])) if s not in held and s.split("-")[0] not in held]


def is_core(store, journal, symbol: str) -> bool:
    s = str(symbol or "").strip().upper()
    core = set(core_list(store, journal))
    return s in core or s.split("-")[0] in core


def from_rows(rows) -> list[str]:
    """Stock Names rows (dicts) that are core: status `core` or stock_type `core` (answer 2 a)."""
    out = []
    for r in rows or []:
        st = str(r.get("status", "")).strip().lower()
        ty = str(r.get("stock_type", "")).strip().lower()
        if (st == "core" or ty == "core") and str(r.get("symbol", "")).strip():
            out.append(r["symbol"])
    return clean(out)
