"""v0.8.1 test plan, part 2: hostile input (cases H1-H5).

Guide references are to docs/current/Aerohero_Product_and_User_Guide_v4.md, section 13.5.
"""
import io
import json
import re
from datetime import date

import pytest
from openpyxl import Workbook

from risk_engine import ai, cli, nse
from risk_engine.importer import load_many, parse_rows
from risk_engine.live import handle_command
from risk_engine.store import Store

from .test_ai_v072 import Script, go, job, queue_one
from .test_ai import env  # noqa: F401  (fixture)
from .test_importer import CONSOLE
from .test_synthesis import api  # noqa: F401  (fixture)

THU = date(2026, 11, 12)
plain = lambda s: re.sub(r"<[^>]+>", "", s)
HDR = CONSOLE[0]


def row(sym="BDL", isin="INE171Z01026", d="2025-05-23", side="buy", qty="1", price="1922", tid="11"):
    return [sym, isin, d, "NSE", "EQ", "EQ", side, "FALSE", qty, price, tid, "O" + tid, d + "T09:35:10"]


def write_csv(path, rows):
    path.write_text("\n".join(",".join(f'"{c}"' for c in r) for r in rows), encoding="utf-8")
    return path


# ---------- H1: Console tradebooks (guide 13.5.3; plan T3) ----------

def test_h1_header_found_below_title_rows_and_any_case():
    rows = [["Tradebook for equity"], [], [h.upper().replace(" ", "  ") for h in HDR], row()]
    trades, warnings = parse_rows(rows)
    assert len(trades) == 1 and not warnings


def test_h1_unreadable_rows_are_skipped_with_the_row_number():
    rows = [HDR, row(), row(qty="abc", tid="12"), row(side="hold", tid="13"), row(d="not a date", tid="14"), row(price="", tid="15")]
    trades, warnings = parse_rows(rows)
    assert [t.trade_id for t in trades] == ["11"]
    assert len(warnings) == 4 and all("skipped (unreadable side, quantity, price or date)" in w for w in warnings)
    assert warnings[0].startswith("Row 3:")


def test_h1_non_equity_rows_are_skipped_and_named():
    trades, warnings = parse_rows(CONSOLE)
    assert any("skipped segment FO (only equity delivery is tracked)" in w for w in warnings)


def test_h1_duplicate_trade_id_in_one_file_is_skipped():
    trades, warnings = parse_rows([HDR, row(), row()])
    assert len(trades) == 1 and warnings == ["Row 3: duplicate of an earlier row (same trade ID), skipped"]


def test_h1_several_files_are_merged_and_deduplicated(tmp_path):
    a = write_csv(tmp_path / "a.csv", [HDR, row(), row(d="2025-06-16", side="sell", tid="12")])
    b = write_csv(tmp_path / "b.csv", [HDR, row(d="2025-06-16", side="sell", tid="12"), row(d="2025-07-01", tid="13")])
    trades, warnings = load_many([a, b])
    assert sorted(t.trade_id for t in trades) == ["11", "12", "13"]


def test_h1_xlsx_first_sheet_is_read(tmp_path):
    wb = Workbook()
    ws = wb.active
    for r in [HDR, row()]:
        ws.append(r)
    wb.create_sheet("other").append(["nothing"])
    p = tmp_path / "tb.xlsx"
    wb.save(p)
    trades, _ = load_many([p])
    assert len(trades) == 1 and trades[0].symbol == "BDL"


def test_h1_importing_the_same_file_again_stores_nothing_twice(tmp_path, capsys):
    f = write_csv(tmp_path / "tb.csv", [HDR, row(), row(d="2025-06-16", side="sell", tid="12")])
    db = str(tmp_path / "r.db")
    cli.main(["--db", db, "import", str(f)])
    cli.main(["--db", db, "import", str(f)])
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0] == "Read 2 trades, stored 2 new (0 already present)."
    assert out[1] == "Read 2 trades, stored 0 new (2 already present)."
    assert len(Store(db).trades()) == 2


def test_h1_warnings_name_the_file(tmp_path, capsys):
    f = write_csv(tmp_path / "tb.csv", [HDR, row(), row(qty="x", tid="12")])
    cli.main(["--db", str(tmp_path / "r.db"), "import", str(f)])
    err = capsys.readouterr().err
    assert "warning: tb.csv: Row 3: skipped" in err


def test_h1_p10_missing_column_gives_a_clear_error_and_stores_nothing(tmp_path, capsys):
    good = write_csv(tmp_path / "good.csv", [HDR, row()])
    bad = write_csv(tmp_path / "bad.csv", [[h for h in HDR if h != "Price"], row()[:9]])
    db = str(tmp_path / "r.db")
    with pytest.raises(SystemExit) as e:
        cli.main(["--db", db, "import", str(good), str(bad)])
    assert e.value.code == 1
    err = capsys.readouterr().err
    assert "bad.csv" in err and "Could not find a header row" in err and "Traceback" not in err
    assert Store(db).trades() == []


def test_h1_p10_old_xls_file_gives_a_clear_error(tmp_path, capsys):
    p = tmp_path / "tb.xls"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    with pytest.raises(SystemExit):
        cli.main(["--db", str(tmp_path / "r.db"), "import", str(p)])
    err = capsys.readouterr().err
    assert "tb.xls" in err and "save it as .xlsx or .csv" in err


def test_h1_p10_price_zero_row_is_skipped():
    trades, warnings = parse_rows([HDR, row(price="0")])
    assert trades == [] and "skipped" in warnings[0]


# ---------- H2: odd symbols in commands (guide 13.5.2) ----------

def _asianpaint():
    from .test_stage3 import asianpaint
    return asianpaint()


def test_h2_lower_case_symbols_are_accepted():
    out = plain(handle_command(_asianpaint(), "/stop asianpaint 250", THU))
    assert "ASIANPAINT" in out and "You don't hold" not in out


def test_h2_ampersand_symbol_is_accepted_and_escaped():
    stv = Store(":memory:")
    stv.add_prices([{"date": "2026-11-11", "isin": "INE101A01026", "symbol": "M&M", "series": "EQ", "open": 3000,
                     "high": 3000, "low": 3000, "close": 3000, "volume": 1}])
    raw = handle_command(stv, "/size m&m 30000 2800 5000", THU)
    assert "M&amp;M" in raw and "10 shares" in plain(raw)


def test_h2_be_suffix_is_ignored_where_the_guide_says():
    stv = _asianpaint()
    be, plain_sym = (plain(handle_command(stv, f"/history {s}", THU)) for s in ("ASIANPAINT-BE", "ASIANPAINT"))
    assert "I have no trades for this symbol" not in be
    assert be.replace("ASIANPAINT-BE", "ASIANPAINT") == plain_sym or "ASIANPAINT" in be.splitlines()[0]
    assert "I have no trades for X" not in plain(handle_command(stv, "/why ASIANPAINT-BE", THU))
    assert "You don't hold" in plain(handle_command(stv, "/stop ASIANPAINT-BE 250", THU))   # exact match, as documented


@pytest.mark.parametrize("cmd,expect", [
    ("/size NOPE 20000 900 2000", "No price for NOPE (not held, and not in NSE data)"),
    ("/stop NOPE 100", "You don't hold NOPE."),
    ("/history NOPE", "I have no trades for this symbol either; check the symbol"),
    ("/foo", "Unknown command /foo."),
])
def test_h2_unknown_symbols_and_commands_get_a_clear_reply(cmd, expect):
    assert expect in plain(handle_command(_asianpaint(), cmd, THU))


@pytest.mark.parametrize("cmd", ["/size", "/size ASIANPAINT", "/stop", "/stop ASIANPAINT", "/history", "/why", "/day",
                                 "/size ASIANPAINT 2 0 0 0 0 0 0", "/stop ASIANPAINT 1 2 3", "/size   ASIANPAINT   20000   340   5000"])
def test_h2_odd_argument_counts_never_crash(cmd):
    out = handle_command(_asianpaint(), cmd, THU)
    assert isinstance(out, str) and out.strip()


def test_h2_p7_synth_refuses_an_unknown_symbol(api):
    c, h = api
    r = c.post("/synthesis/run", headers=h, json={"symbols": ["NOPE"], "end": "2026-11-14"}).json()
    assert r["ok"] is False and r["reason"] == "unknown_symbol" and "NOPE" in r["message"]


# ---------- H3: huge, zero, negative, non-numeric numbers (guide 13.5.1) ----------
# The replies are covered case by case in test_v081_money (M8, P1, P9); here, every token mix must answer in words.

TOKENS = ["0", "-1", "1e12", "abc", "", "1.5L", "20k", "14%", "atr", "@0", "@-5", "nan", "inf", "999999999999999999999"]


@pytest.mark.parametrize("amount", ["0", "-1", "1e12", "abc", "20k", "1.5L"])
@pytest.mark.parametrize("stop", ["0", "-1", "340", "14%", "atr", "abc"])
def test_h3_size_answers_or_explains_for_every_mix(amount, stop):
    out = plain(handle_command(_asianpaint(), f"/size ASIANPAINT {amount} {stop} 5000", THU))
    assert out.strip()


def test_h3_huge_amount_is_answered_literally():
    out = plain(handle_command(_asianpaint(), "/size ASIANPAINT 1e12 340 5000", THU))
    assert "shares" in out                                       # documented: no upper limit


# ---------- H4: malformed NSE responses (guide 8.4, 13.5.4) ----------

class _Resp(io.BytesIO):
    def __init__(self, body, enc=""):
        super().__init__(body)
        self.headers = {"Content-Encoding": enc}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def client(body):
    return nse.NSEClient(pause=0, opener=lambda req, timeout: _Resp(body))


def test_h4_html_instead_of_json_is_an_nse_error():
    with pytest.raises(nse.NSEError, match="not JSON"):
        client(b"<html><body>Please wait</body></html>").announcements("ASIANPAINT", "01-11-2026", "12-11-2026")


def test_h4_access_denied_page_is_recognised():
    with pytest.raises(nse.NSEError, match="access denied"):
        client(b"<html><h1>Access Denied</h1></html>").board_meetings("ASIANPAINT")


@pytest.mark.parametrize("body", [b"[]", b"{}", b'{"data": []}'])
def test_h4_empty_answers_are_a_quiet_day(body):
    data = client(body).announcements("ASIANPAINT", "01-11-2026", "12-11-2026")
    assert nse.parse_announcements(data, "ASIANPAINT") == []


@pytest.mark.parametrize("data", [[{"unexpected": 1}], [{"desc": None, "an_dt": None}], {"data": [{"sm_name": "x"}]}])
def test_h4_missing_fields_do_not_crash_the_parsers(data):
    for parse in (nse.parse_announcements, nse.parse_insider, nse.parse_sast, nse.parse_shareholding):
        out = parse(data, "ASIANPAINT")
        assert isinstance(out, list)


def test_h4_one_failing_data_set_is_reported_and_the_run_continues():
    """Already covered in test_filings (one failing data set reported, the rest stored; stops early after refusals)."""
    from . import test_filings
    assert hasattr(test_filings, "test_one_failing_data_set_is_reported_and_the_rest_stored")
    assert hasattr(test_filings, "test_run_stops_early_when_nse_keeps_refusing")


def test_h4_p3_price_file_without_usable_rows_is_not_marked_as_stored():
    stv = Store(":memory:")
    stv.add_price_day("2026-11-11", [])
    assert "2026-11-11" not in stv.price_dates()


# ---------- H5: malformed Gemini replies (guide 9.3, 9.4, 13.5.4) ----------

def bad(content, finish="stop"):
    return 200, json.dumps({"choices": [{"message": {"content": content}, "finish_reason": finish}],
                            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}).encode()


@pytest.mark.parametrize("reply", [bad("not json at all"), bad('{"wrong": "structure"}'), bad('{"summary": "cut', "length"),
                                   bad("[1, 2, 3]")])
def test_h5_bad_reply_is_refused_not_stored_and_kept_in_the_call_log(env, reply):
    st, j = env
    queue_one(j)
    go(st, j, Script(gemini_3_8_flash=[reply]))
    assert j.db.execute("SELECT COUNT(*) FROM analyses").fetchone()[0] == 0
    calls = j.db.execute("SELECT COUNT(*), SUM(outcome='ok') FROM ai_calls").fetchone()
    assert calls[0] == 2                                   # the first try and one retry with a correction
    assert job(j)["attempts"] == 1 and job(j)["status"] != "done"


def test_h1_replace_with_a_bad_file_keeps_the_stored_trades(tmp_path, capsys):
    good = write_csv(tmp_path / "good.csv", [HDR, row()])
    bad = write_csv(tmp_path / "bad.csv", [["nothing", "here"]])
    db = str(tmp_path / "r.db")
    cli.main(["--db", db, "import", str(good)])
    with pytest.raises(SystemExit):
        cli.main(["--db", db, "import", "--replace", str(bad)])
    assert len(Store(db).trades()) == 1


def test_h2_p7_prepare_does_not_refuse_so_n8n_never_says_switched_off(api):
    """Kite – Weekly Synthesis sends any ok:false from prepare to its 'switched off' message (Synthesis On?),
    so the unknown-symbol refusal comes from /synthesis/run, whose reason n8n shows as it is."""
    c, h = api
    assert c.post("/synthesis/prepare", headers=h, json={"symbols": ["NOPE"], "end": "2026-11-14"}).json()["ok"] is True
