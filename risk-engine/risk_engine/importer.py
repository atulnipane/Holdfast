"""Read a Zerodha Console tradebook (CSV or XLSX) into Trade objects."""
from __future__ import annotations

import csv
import re
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

from .models import Trade

REQUIRED = {"symbol", "trade_date", "trade_type", "quantity", "price"}


def norm_header(h) -> str:
    """'Trade Date' / 'trade_date' / ' TRADE DATE ' -> 'trade_date'."""
    return re.sub(r"[^a-z0-9]+", "_", str(h or "").strip().lower()).strip("_")


def to_number(v) -> float | None:
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("₹", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def to_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            pass
    return None


def to_datetime(v) -> datetime | None:
    if isinstance(v, datetime):
        return v
    s = str(v or "").strip()
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _rows_from_file(path: Path) -> list[list]:
    if path.suffix.lower() == ".xls":                                   # P10: the old Excel format cannot be read
        raise ValueError("this is an old .xls file; open it in Excel and save it as .xlsx or .csv")
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        ws = load_workbook(path, read_only=True, data_only=True).worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    with path.open(newline="", encoding="utf-8-sig") as f:
        return [row for row in csv.reader(f)]


def parse_rows(rows: list[list]) -> tuple[list[Trade], list[str]]:
    """Find the header row (Console XLSX exports start with title rows), then parse trades."""
    warnings: list[str] = []
    header_idx = None
    for i, row in enumerate(rows[:50]):
        names = {norm_header(c) for c in row}
        if REQUIRED <= names:
            header_idx = i
            break
    if header_idx is None:
        raise ValueError("Could not find a header row with Symbol, Trade Date, Trade Type, Quantity and Price.")
    cols = [norm_header(c) for c in rows[header_idx]]
    trades: list[Trade] = []
    seen: set[tuple] = set()
    for n, raw in enumerate(rows[header_idx + 1:], start=header_idx + 2):
        rec = {cols[i]: raw[i] for i in range(min(len(cols), len(raw))) if cols[i]}
        symbol = str(rec.get("symbol") or "").strip()
        if not symbol:
            continue
        side = str(rec.get("trade_type") or "").strip().lower()
        qty, price, d = to_number(rec.get("quantity")), to_number(rec.get("price")), to_date(rec.get("trade_date"))
        segment = str(rec.get("segment") or "").strip()
        if side not in ("buy", "sell") or not qty or qty <= 0 or price is None or price <= 0 or d is None:   # P10: price 0
            warnings.append(f"Row {n}: skipped (unreadable side, quantity, price or date): {raw}")
            continue
        if segment and segment.upper() != "EQ":
            warnings.append(f"Row {n}: skipped segment {segment} (only equity delivery is tracked)")
            continue
        t = Trade(
            symbol=symbol, isin=str(rec.get("isin") or "").strip(), trade_date=d, side=side, qty=qty, price=price,
            exchange=str(rec.get("exchange") or "").strip(), segment=segment, series=str(rec.get("series") or "").strip(),
            trade_id=str(rec.get("trade_id") or "").strip(), order_id=str(rec.get("order_id") or "").strip(),
            exec_time=to_datetime(rec.get("order_execution_time")), seq=n,
        )
        dedupe = (t.trade_id, t.order_id, t.key, t.side, t.qty, t.price, t.exec_time or t.trade_date)
        if t.trade_id and t.trade_id.lower() not in ("x", "d") and dedupe in seen:
            warnings.append(f"Row {n}: duplicate of an earlier row (same trade ID), skipped")
            continue
        seen.add(dedupe)
        trades.append(t)
    trades.sort(key=lambda t: t.sort_key)
    return trades, warnings


def load_tradebook(path: str | Path) -> tuple[list[Trade], list[str]]:
    return parse_rows(_rows_from_file(Path(path)))


def load_many(paths: Iterable[str | Path]) -> tuple[list[Trade], list[str]]:
    """Several yearly exports can be combined; overlapping rows are de-duplicated by trade ID."""
    all_rows: list[Trade] = []
    warnings: list[str] = []
    seen = set()
    for p in paths:
        try:
            trades, w = load_tradebook(p)
        except UnicodeDecodeError:                                      # P10: name the file, never a raw traceback
            raise ValueError(f"{Path(p).name}: not a readable CSV or XLSX file") from None
        except ValueError as e:
            raise ValueError(f"{Path(p).name}: {e}") from None
        warnings += [f"{Path(p).name}: {x}" for x in w]
        for t in trades:
            k = (t.trade_id, t.order_id, t.key, t.side, t.qty, t.price, t.exec_time or t.trade_date)
            if t.trade_id and k in seen:
                continue
            seen.add(k)
            all_rows.append(t)
    all_rows.sort(key=lambda t: t.sort_key)
    return all_rows, warnings
