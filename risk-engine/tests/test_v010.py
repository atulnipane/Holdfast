"""v0.10.0 test plan (docs/versions/v0.10/tests/test-plan.md), cases CK1-CK10: core stocks get research and
analysis like a holding (marked 🏛), never positions or stops; everything off while core_enabled is off."""
import re
from datetime import date

import pytest

import risk_engine.service as service
from risk_engine import analyst, capture, core, delivery, synthesis
from risk_engine.live import evaluate_positions
from risk_engine.store import Store

from .test_synthesis import END, Gem, env, run  # noqa: F401  (env is a fixture)

plain = lambda s: re.sub(r"<[^>]+>", "", s)
CORE = "CORECO"


@pytest.fixture
def cenv(env):
    """The synthesis test world (TESTCO held, AAWATCH watched) plus one core stock, with core_enabled on."""
    st, j = env
    s = st.settings(); s.core_enabled = True; s.filings_enabled = True; st.save_settings(s)
    core.remember(j, [CORE.lower(), " TESTCO ", CORE])                # TESTCO is held: never core (answer 3)
    j.upsert("filings", [{"id": "FC1", "symbol": CORE, "cls": "material", "subject": "order", "summary": "Big order",
                          "filed_at": "2026-11-12T10:00:00", "material": 1}], keep=())
    return st, j


def switch_off(st):
    s = st.settings(); s.core_enabled = False; st.save_settings(s)


# ---------- CK1: the core list ----------

def test_ck1_core_list_is_remembered_clean_and_never_includes_a_zerodha_holding(cenv):
    st, j = cenv
    assert j.get_meta("core") == [CORE, "TESTCO"]                        # stored as sent, cleaned
    assert core.core_list(st, j) == [CORE]                               # TESTCO is held in Zerodha: satellite
    assert core.is_core(st, j, "coreco") and core.is_core(st, j, "CORECO-BE") and not core.is_core(st, j, "TESTCO")


def test_ck1_an_empty_list_clears_core_and_rows_are_read_by_status_or_type(cenv):
    st, j = cenv
    assert core.from_rows([{"symbol": "a1", "status": "core"}, {"symbol": "B2", "stock_type": "Core", "status": "watch"},
                           {"symbol": "C3", "status": "held"}, {"symbol": " ", "status": "core"}]) == ["A1", "B2"]
    core.remember(j, [])
    assert core.core_list(st, j) == []


def test_ck1_ck8_with_the_switch_off_core_is_ignored(cenv):
    st, j = cenv
    switch_off(st)
    assert core.core_list(st, j) == [] and not core.is_core(st, j, CORE)


# ---------- CK2: fetch order ----------

def test_ck2_fetch_order_is_holdings_then_core_then_watchlist(cenv, monkeypatch):
    st, j = cenv
    monkeypatch.setattr(service, "journal", lambda: j)
    syms = service._filings_symbols(st, ["AAWATCH", CORE, "testco"], True)
    assert syms == ["TESTCO", CORE, "AAWATCH"]                          # core never repeated as watchlist
    service._remember_core(None)                                         # a back-fill request without the list
    assert service._filings_symbols(st, [], True) == ["TESTCO", CORE]    # uses the remembered one
    switch_off(st)
    assert service._filings_symbols(st, ["AAWATCH"], True) == ["TESTCO", "AAWATCH"]


# ---------- CK3: messages ----------

def test_ck3_core_stocks_are_marked_and_ordered_in_every_message(cenv):
    st, j = cenv
    syms, marks = delivery.universe(st, j)
    assert syms == ["TESTCO", CORE, "AAWATCH"]
    assert delivery.mark(CORE, marks) == f"🏛 <b>{CORE}</b>" and delivery.mark("AAWATCH", marks).startswith("👀")
    assert delivery.mark("TESTCO", marks) == "<b>TESTCO</b>"
    brief = delivery.morning_brief(st, j, date(2026, 11, 13))
    assert f"🏛 <b>{CORE}</b>" in brief                                  # its filing, marked
    assert "Holdings, 🏛 core and 👀 watchlist (3 stocks)" in plain(brief)


def test_ck3_ck8_without_core_the_old_wording_stays(cenv):
    st, j = cenv
    switch_off(st)
    syms, marks = delivery.universe(st, j)
    assert CORE not in syms and delivery.who(marks) == "holdings and 👀 watchlist"


# ---------- CK4: AI queue ----------

def test_ck4_core_backfill_comes_after_every_other_backfill(cenv):
    st, j = cenv
    for sym in ("TESTCO", CORE):
        j.upsert("filings", [{"id": f"T-{sym}", "symbol": sym, "cls": "call", "subject": "transcript", "summary": "call",
                              "filed_at": "2026-11-05T10:00:00", "material": 0}], keep=())
    analyst.enqueue_mgmt_backfill(j, ["TESTCO", CORE], core=core.core_list(st, j))
    pr = {r["symbol"]: r["priority"] for r in j.db.execute("SELECT symbol, priority FROM ai_jobs WHERE kind='mgmt_view'")}
    assert pr == {"TESTCO": 5, CORE: 6}


def test_ck4_ck6_a_new_result_of_a_core_stock_with_a_reason_queues_its_thesis_check(cenv):
    st, j = cenv
    capture.cmd_why(st, j, [CORE, "Order book doubling"])
    analyst._thesis_after(st, j, CORE, "new result")
    assert j.db.execute("SELECT COUNT(*) FROM ai_jobs WHERE kind='thesis_check' AND symbol=?", (CORE,)).fetchone()[0] == 1


# ---------- CK5: synthesis ----------

def test_ck5_the_saturday_plan_includes_core_rows(cenv, monkeypatch):
    st, j = cenv
    monkeypatch.setattr(service, "journal", lambda: j)
    body = service.SynthIn(stocks=[{"symbol": "AAWATCH", "status": "watch"}, {"symbol": "NEWCORE", "status": "core", "stock_type": "core"},
                                   {"symbol": "OLD", "status": "sold"}], end="2026-11-14")
    syms, _ = service._synth_plan(st, body)
    assert syms == sorted(["AAWATCH", "NEWCORE", CORE, "TESTCO"])
    switch_off(st)
    assert "NEWCORE" not in service._synth_plan(st, body)[0] and CORE not in service._synth_plan(st, body)[0]


def test_ck5_ck6_core_synthesis_is_ordered_marked_and_thesis_checked(cenv):
    st, j = cenv
    capture.cmd_why(st, j, [CORE, "Order book doubling"])
    synthesis.queue_weeks(j, ["AAWATCH", CORE, "TESTCO"], [END])
    gem = Gem()
    run(st, j, gem)
    core_prompts = [u for u in gem.users if f"Stock: {CORE} (" in u]
    assert any("core holding" in u for u in core_prompts)
    assert len([u for u in gem.users if "Order book doubling" in u]) == 1     # its thesis check ran with the reason
    msg = synthesis.digest(st, j, ["AAWATCH", CORE, "TESTCO"], [END])["messages"][0]
    assert msg.index("<b>TESTCO</b>") < msg.index(f"🏛 <b>{CORE}</b>") < msg.index("👀 <b>AAWATCH</b>")


# ---------- CK6, CK7: reasons ----------

def test_ck6_why_saves_a_reason_for_a_core_stock_without_orders(cenv):
    st, j = cenv
    out = capture.cmd_why(st, j, [CORE.lower(), "Long", "runway", "in", "defence"])
    assert out.startswith(f"🏛 Saved your reason for {CORE}")
    assert [r["text"] for r in synthesis.reasons(j, CORE)] == ["Long runway in defence"]
    assert "Long runway in defence" in plain(capture.cmd_why(st, j, [CORE]))


def test_ck7_ck8_why_still_refuses_unknown_stocks_and_core_when_off(cenv):
    st, j = cenv
    assert "I have no trades for NOPE" in capture.cmd_why(st, j, ["NOPE", "anything"])
    switch_off(st)
    assert f"I have no trades for {CORE}" in capture.cmd_why(st, j, [CORE, "anything"])


# ---------- CK9: never positions ----------

def test_ck9_core_stocks_never_get_positions_stops_or_heat(cenv):
    st, j = cenv
    _, ev = evaluate_positions(st, date(2026, 11, 13))
    assert CORE not in {e["view"].symbol for e in ev}
    from risk_engine.live import handle_command
    assert CORE not in plain(handle_command(st, "/risk", date(2026, 11, 13)))


# ---------- CK10: known for /synth ----------

def test_ck10_a_core_stock_is_known_to_synth(cenv):
    st, j = cenv
    assert service._unknown(st, j, [CORE]) == []
    j.db.execute("DELETE FROM filings WHERE symbol=?", (CORE,)); j.db.commit()
    assert service._unknown(st, j, [CORE]) == []                         # known because it is core
    switch_off(st)
    assert service._unknown(st, j, [CORE]) == [CORE]
