from pathlib import Path

from openpyxl import Workbook

from risk_engine.importer import load_tradebook, parse_rows

CONSOLE = [
    ["Symbol", "ISIN", "Trade Date", "Exchange", "Segment", "Series", "Trade Type", "Auction", "Quantity", "Price",
     "Trade ID", "Order ID", "Order Execution Time"],
    ["BDL", "INE171Z01026", "2025-05-23", "NSE", "EQ", "EQ", "buy", "FALSE", "1", "1922", "11", "21", "2025-05-23T09:35:10"],
    ["BDL", "INE171Z01026", "2025-06-16", "NSE", "EQ", "EQ", "sell", "FALSE", "1", "1826.5", "12", "22", "2025-06-16T09:40:02"],
    ["ETERNAL-BE", "INE000Y01011", "2025-07-01", "NSE", "EQ", "BE", "buy", "FALSE", "4", "1,044.94", "13", "23", "2025-07-01T10:00:00"],
    ["ETERNAL", "INE000Y01011", "2025-08-01", "NSE", "EQ", "EQ", "buy", "FALSE", "2", "900", "14", "24", "2025-08-01T10:00:00"],
    ["NIFTY25AUGFUT", "", "2025-08-02", "NFO", "FO", "", "buy", "FALSE", "75", "24000", "15", "25", ""],
]


def test_console_headers_and_values():
    trades, warnings = parse_rows(CONSOLE)
    assert [t.symbol for t in trades] == ["BDL", "BDL", "ETERNAL-BE", "ETERNAL"]
    assert trades[2].price == 1044.94
    assert trades[0].exec_time.hour == 9
    assert any("segment FO" in w for w in warnings)


def test_isin_keeps_series_change_one_position():
    from risk_engine.ledger import build_ledgers
    from risk_engine.models import Settings
    trades, _ = parse_rows(CONSOLE)
    ledgers = build_ledgers(trades, Settings())
    stl = ledgers["INE000Y01011"]
    assert stl.symbol == "ETERNAL" and sum(t.held for t in stl.tranches) == 6


def test_xlsx_with_title_rows(tmp_path: Path):
    wb = Workbook(); ws = wb.active
    ws.append(["Client ID", "XX0000"]); ws.append(["Tradebook for Equity"]); ws.append([])
    for r in CONSOLE[:3]:
        ws.append(r)
    p = tmp_path / "tb.xlsx"; wb.save(p)
    trades, _ = load_tradebook(p)
    assert len(trades) == 2 and trades[1].side == "sell"
