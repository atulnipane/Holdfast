"""Stage 6B: NSE parsers, tested on real responses saved from your connection (Nov 2026)."""
import gzip
import io
import json
from pathlib import Path

import pytest

from risk_engine import nse

F = Path(__file__).parent / "fixtures" / "nse"
load = lambda name: json.loads((F / name).read_text())
A = pytest.approx


def test_announcements_classified():
    rows = nse.parse_announcements(load("nse_HINDUNILVR_announcements.json"), "HINDUNILVR")
    assert len(rows) == 101 and len({r["id"] for r in rows}) == 101
    transcripts = [r for r in rows if r["subject"] == "transcript"]
    assert len(transcripts) >= 4 and all(r["cls"] == "call" and r["pdf_url"].endswith(".pdf") for r in transcripts)
    assert any(r["subject"] == "presentation" for r in rows)
    asianpaint = nse.parse_announcements(load("nse_ASIANPAINT_announcements.json"), "ASIANPAINT")
    by = lambda cat: {r["cls"] for r in asianpaint if r["category"] == cat}
    assert by("Copy of Newspaper Publication") == {"routine"}
    assert by("Trading Window") == {"routine"}
    assert by("Amalgamation/Merger") == {"material"}                         # critical events are material
    assert by("Change in Auditors") == {"material"} and by("Credit Rating") == {"material"}
    assert {r["cls"] for r in asianpaint if "IEPF" in r["summary"]} == {"routine"}
    assert "results" in by("Outcome of Board Meeting")
    sast = [r for r in asianpaint if "SAST" in r["summary"]]
    assert sast and all(r["cls"] == "ownership" for r in sast)
    latest = max(asianpaint, key=lambda r: r["filed_at"])
    assert latest["filed_at"] == "2026-11-25T17:03:35" and latest["nse_summary"].startswith("Asian Paints Limited has intimated")


def test_calendar_merges_board_meetings_and_events():
    cal = nse.parse_calendar(load("nse_ASIANPAINT_board_meetings.json"), load("nse_ASIANPAINT_event_calendar.json"), "ASIANPAINT")
    oct_ = [c for c in cal if c["date"] == "2026-10-29"]
    assert [c["kind"] for c in oct_] == ["results"]                      # one entry, not intimation + results
    assert any(c["date"] == "2026-07-29" and c["kind"] == "results" for c in cal)


def test_corporate_actions_and_multipliers():
    real = nse.parse_corporate_actions(load("nse_ASIANPAINT_corporate_actions.json"), "ASIANPAINT")
    assert any(a["kind"] == "dividend" and a["amount"] == A(5.75) and a["ex_date"] == "2026-11-04" for a in real)
    acts = nse.parse_corporate_actions(load("nse_DEMOCO_corporate_actions.json"), "DEMOCO")   # made up: bonuses, a split
    bonus = next(a for a in acts if a["subject"] == "Bonus 4:1")
    assert bonus["ex_date"] == "2026-02-12" and nse.share_multiplier(bonus) == 5          # 4 new per 1 held
    split = next(a for a in acts if a["kind"] == "split")
    assert nse.share_multiplier(split) == 10                                              # ₹10 → ₹1 face value
    assert nse.share_multiplier(next(a for a in acts if a["subject"] == "Bonus 1:5")) == A(1.2)
    special = next(a for a in acts if "Special" in a["subject"])
    assert special["kind"] == "dividend" and special["amount"] == A(2.5)
    assert any(a["kind"] == "agm" for a in acts)


def test_ownership_parsers():
    pit = nse.parse_insider(load("nse_ASIANPAINT_insider_pit.json"), "ASIANPAINT")
    bought = next(r for r in pit if r["mode"] == "Market Purchase")
    assert bought["action"] == "buy" and bought["quantity"] == 56235 and bought["pct_after"] == A(0.02)
    assert any(r["action"] == "pledge" for r in pit) and any(r["action"] == "pledge revoke" for r in pit)
    sast = nse.parse_sast(load("nse_ASIANPAINT_sast_reg29.json"), "ASIANPAINT")
    assert sast and sast[0]["kind"] in ("promoter", "substantial") and sast[0]["pct_after"] is not None
    shp = nse.parse_shareholding(load("nse_ASIANPAINT_shareholding.json"), "ASIANPAINT")
    latest = shp[-1]
    assert latest["date_from"] == "2026-09-30" and latest["pct_after"] == A(52.65) and latest["pct_before"] == A(52.63)
    assert latest["flag"] == "promoter_up"                                                  # stake rose: flagged too (6B-8)


def test_results_list_sorted_and_xbrl_figures():
    lst = nse.parse_results_list(load("nse_ASIANPAINT_financial_results.json"), "ASIANPAINT")
    assert lst[0]["period_end"] == "2024-12-31" and lst[0]["period_end"] >= lst[-1]["period_end"]
    meta = {"symbol": "ASIANPAINT", "isin": "INE021A01018", "filed_at": "2025-02-20", "xbrl_url": "x"}
    r = nse.parse_results_xbrl((F / "xbrl_results_ASIANPAINT.xml").read_bytes(), meta)
    assert r["period_end"] == "2026-09-30" and r["basis"] == "standalone" and r["audited"] == "Audited"
    assert r["revenue"] == A(84_538_300_000) and r["net_profit"] == A(10_955_500_000)
    assert r["ebitda"] == A(14_680_900_000 + 326_800_000 + 2_706_100_000 - 3_311_200_000)  # PBT + interest + depreciation − other income
    s = nse.parse_results_xbrl((F / "xbrl_results_HINDUNILVR.xml").read_bytes(), {"symbol": "HINDUNILVR"})
    assert s and s["revenue"] and s["net_profit"] is not None
    assert nse.parse_results_xbrl("<xbrl></xbrl>", {}) is None


class FakeResp:
    def __init__(self, body, enc=""):
        self._b, self.headers = body, {"Content-Encoding": enc}
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): pass


def test_client_gzip_denied_and_params():
    seen = []
    def opener(req, timeout):
        seen.append(req.full_url)
        if "denied" in req.full_url:
            return FakeResp(b"<HTML><HEAD><TITLE>Access Denied</TITLE>")
        return FakeResp(gzip.compress(b'[{"a": 1}]'), "gzip")
    c = nse.NSEClient(pause=0, opener=opener)
    assert c.board_meetings("ASIANPAINT") == [{"a": 1}] and "index=equities&symbol=ASIANPAINT" in seen[0]
    with pytest.raises(nse.NSEError, match="access denied"):
        c.api("denied")
    assert "from_date" not in c.insider_trades("ASIANPAINT").__repr__() and "from_date" not in seen[-1]


def test_dates():
    assert nse.ts("13-Nov-2026 17:10:26") == "2026-11-13T17:10:26"
    assert nse.ts("30-SEP-2026") == "2026-09-30" and nse.ts("None") is None and nse.ts("05-Oct-2026 12:43") == "2026-10-05T12:43:00"


def test_integrated_filing_list_covers_recent_quarters():
    lst = nse.parse_integrated_list(load("nse_ASIANPAINT_integrated_results.json"), "ASIANPAINT")
    assert lst[0]["period_end"] == "2026-09-30" and {r["basis"] for r in lst[:2]} == {"standalone", "consolidated"}
    assert all(r["xbrl_url"].endswith(".xml") for r in lst)
    merged = nse.merged_results_list(load("nse_ASIANPAINT_integrated_results.json"), load("nse_ASIANPAINT_financial_results.json"), "ASIANPAINT")
    ends = [r["period_end"] for r in merged if r["basis"] == "standalone"]
    assert ends[:4] == ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31"]        # the 4 back-fill quarters
    assert "2024-12-31" in ends and len(ends) == len(set(ends))                           # legacy quarters, no duplicates


def test_xbrl_quarter_found_by_dates_not_label():
    # an integrated-style file: different context IDs, a year-to-date context, and a segment context
    xml = """<xbrli:xbrl>
      <xbrli:context id="Q_cur"><xbrli:entity/><xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
      <xbrli:context id="H1"><xbrli:entity/><xbrli:period><xbrli:startDate>2026-04-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
      <xbrli:context id="Q_seg"><xbrli:entity><xbrli:segment>x</xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2026-07-01</xbrli:startDate><xbrli:endDate>2026-09-30</xbrli:endDate></xbrli:period></xbrli:context>
      <in-capmkt:RevenueFromOperations contextRef="H1" unitRef="INR">900</in-capmkt:RevenueFromOperations>
      <in-capmkt:RevenueFromOperations contextRef="Q_seg" unitRef="INR">111</in-capmkt:RevenueFromOperations>
      <in-capmkt:RevenueFromOperations contextRef="Q_cur" unitRef="INR">480</in-capmkt:RevenueFromOperations>
      <in-capmkt:ProfitLossForPeriod contextRef="Q_cur" unitRef="INR">60</in-capmkt:ProfitLossForPeriod>
    </xbrli:xbrl>"""
    r = nse.parse_results_xbrl(xml, {"symbol": "X", "period_end": "2026-09-30", "basis": "standalone"})
    assert r["revenue"] == 480 and r["net_profit"] == 60                                   # quarter, not H1 or a segment
