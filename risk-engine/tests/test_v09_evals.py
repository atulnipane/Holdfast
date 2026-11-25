"""v0.9: the code checks of the AI analyses (AE1–AE3), test plan docs/versions/v0.9/tests/test-plan.md.
Made-up company TESTCO, made-up documents and figures, in-memory journals, pinned dates."""
import base64
import json

import pytest

import risk_engine.service as service
from risk_engine import ai, analyst, cli, delivery, evals, synthesis
from risk_engine.journal import Journal
from risk_engine.store import Store

from .test_ai import FakeGemini, env, result  # noqa: F401  (env is a fixture)
from .test_synthesis import api  # noqa: F401  (fixture)

URL_T, URL_P = "https://docs.example/t.pdf", "https://docs.example/p.pdf"
TRANSCRIPT = ["Cover letter", "Opening remarks. Margins dipped due to one-off\nfreight costs this quarter.",
              "We expect 20% growth\nin FY27, driven by exports. We are reaching 17 to 18 percent margins by FY27."]
PRESENTATION = ["Title slide", "Capacity: 2x by FY28"]


def journal_with_docs() -> Journal:
    j = Journal(":memory:")
    j.add_document(URL_T, "TESTCO", "transcript", "\f".join(TRANSCRIPT) + " " + "word " * 200, 3)
    j.add_document(URL_P, "TESTCO", "presentation", "\f".join(PRESENTATION) + " " + "word " * 200, 2)
    return j


def mv(j, sections, promises=(), urls=(URL_T, URL_P)) -> dict:
    data = {"title": "t", "summary_lines": ["x"], "sections": sections, "promises": list(promises)}
    aid = j.add_analysis("mgmt", "TESTCO", "t", "body", data, "x", "gemini-test", "mv-2", inputs=list(urls), period="2026-09-30")
    return evals.check_mv(j, j.analysis(aid), data)


def pt(quote, page, point="p"):
    return {"point": point, "quote": quote, "page": page}


# ---------------- 1. quotes (AE1) ----------------

def test_c1_quote_on_its_cited_page_passes_01_and_02():
    r = mv(journal_with_docs(), {"guidance": [pt("we expect 20% growth in FY27", 3)]})
    assert r["EV-MV-01"]["verdict"] == r["EV-MV-02"]["verdict"] == r["EV-MV-03"]["verdict"] == "pass"


def test_c2_case_spaces_line_breaks_and_punctuation_do_not_count():
    r = mv(journal_with_docs(), {"past_explained": [pt("MARGINS dipped — due to one-off freight-costs", 2)]})
    assert r["EV-MV-01"]["verdict"] == "pass" and r["EV-MV-02"]["verdict"] == "pass"


def test_c3_quote_on_another_page_fails_02_and_names_the_page():
    r = mv(journal_with_docs(), {"guidance": [pt("we expect 20% growth", 2)]})
    assert r["EV-MV-01"]["verdict"] == "pass" and r["EV-MV-02"]["verdict"] == "fail"
    item = r["EV-MV-02"]["detail"]["items"][0]
    assert item["result"] == "on another page" and "transcript p.3" in item["found_on"]
    assert r["EV-MV-02"]["summary"] == "1 of 1 quotes not on the cited page"


def test_c4_quote_found_nowhere_fails_01_and_02_ignores_it():
    r = mv(journal_with_docs(), {"guidance": [pt("reaching 18 percent margins by FY27", 3), pt("we expect 20% growth", 3)]})
    assert r["EV-MV-01"]["verdict"] == "fail" and r["EV-MV-01"]["summary"] == "1 of 2 quotes not found in the documents"
    assert r["EV-MV-02"]["verdict"] == "pass" and r["EV-MV-02"]["summary"] == "all 1 found quotes on their cited page"


def test_c5_quote_with_an_ellipsis_passes_when_every_part_is_on_the_page():
    j = journal_with_docs()
    assert mv(j, {"guidance": [pt("We expect 20% growth … driven by exports", 3)]})["EV-MV-02"]["verdict"] == "pass"
    assert mv(j, {"guidance": [pt("We expect 20% growth ... freight costs", 3)]})["EV-MV-01"]["verdict"] == "fail"


def test_c6_either_document_counts():
    r = mv(journal_with_docs(), {"capex": [pt("Capacity: 2x by FY28", 2)]})
    assert r["EV-MV-01"]["verdict"] == "pass" and r["EV-MV-02"]["verdict"] == "pass"


@pytest.mark.parametrize("page", [None, 0, "p. 3", 2.5, True])
def test_c7_a_point_without_a_whole_number_page_fails_03(page):
    r = mv(journal_with_docs(), {"guidance": [pt("we expect 20% growth", page)]})
    assert r["EV-MV-03"]["verdict"] == "fail"


def test_c7_a_page_given_as_digits_counts_and_a_promise_without_a_quote_fails_01():
    j = journal_with_docs()
    assert mv(j, {"guidance": [pt("we expect 20% growth", "3")]})["EV-MV-03"]["verdict"] == "pass"
    r = mv(j, {}, promises=[{"metric": "growth", "target": "20%", "horizon": "FY27", "quote": "", "page": 3}])
    assert r["EV-MV-01"]["verdict"] == "fail"


def test_c8_no_points_is_na():
    r = mv(journal_with_docs(), {"guidance": []})
    assert {v["verdict"] for v in r.values()} == {"na"} and set(r) == {"EV-MV-01", "EV-MV-02", "EV-MV-03"}


def test_c9_documents_not_stored_is_na_with_the_reason():
    r = mv(Journal(":memory:"), {"guidance": [pt("we expect 20% growth", 3)]}, urls=["https://docs.example/gone.pdf"])
    assert r["EV-MV-01"]["verdict"] == r["EV-MV-02"]["verdict"] == "na"
    assert "not stored" in r["EV-MV-01"]["summary"] and r["EV-MV-03"]["verdict"] == "pass"


# ---------------- 2. numbers (AE2) ----------------

def ra_journal(**over) -> Journal:
    """Quarters to Sep 2026 (Q2 FY27), Jun 2026 (Q1 FY27) and Sep 2025 (Q2 FY26)."""
    j = Journal(":memory:")
    rows = [result("TESTCO", "2026-09-30", 12_500_000_000, 1_500_000_000), result("TESTCO", "2026-06-30", 8_726_600_000, 872_660_000),
            result("TESTCO", "2025-09-30", 10_000_000_000, -174_000_000)]
    for r in rows:
        r.update(eps=4.14 if r["period_end"] == "2026-09-30" else 3.38, ebitda=r["revenue"] * 0.2992)
        r.update(over.get(r["period_end"], {}))
    j.upsert("results", rows)
    return j


def ra(j, **texts) -> dict:
    data = {"title": "t", "summary_lines": ["x"], "headline": "", "revenue": "", "margins": "", "profit": "", "trend": "",
            "watch": "", **texts}
    aid = j.add_analysis("results", "TESTCO", "t", "b", data, "x", "gemini-test", "ra-2", period="2026-09-30",
                         inputs=["results:2026-09-30:consolidated", "results:2026-06-30:consolidated"])
    return evals.check_ra(j, j.analysis(aid), data)


def test_r1_revenue_in_crores_matches_and_a_wrong_unit_fails():
    j = ra_journal()
    assert ra(j, revenue="Revenue was ₹1,250 Cr.")["EV-RA-01"]["verdict"] == "pass"
    assert ra(j, revenue="Revenue was ₹125 Cr.")["EV-RA-01"]["verdict"] == "fail"


def test_r2_the_precision_shown_counts():
    j = ra_journal(**{"2026-09-30": {"revenue": 12_504_000_000}})
    assert ra(j, revenue="Revenue was ₹1,250.4 Cr.")["EV-RA-01"]["verdict"] == "pass"
    assert ra(j, revenue="Revenue was ₹1,251 Cr.")["EV-RA-01"]["verdict"] == "fail"
    assert ra(j, revenue="Revenue was Rs. 1,250 crores.")["EV-RA-01"]["verdict"] == "pass"


def test_r3_million_lakh_and_billion_are_converted():
    j = ra_journal()
    r = ra(j, profit="Net profit rose to ₹150 Cr from ₹872.66 million (₹87.27 Cr) in Q1 FY27.")
    items = r["EV-RA-02"]["detail"]["items"]          # the figure in brackets is the same one: both tied to Q1 FY27
    assert [i["quarter"] for i in items] == ["2026-09-30", "2026-06-30", "2026-06-30"]
    assert [i["result"] for i in items] == ["match", "match", "match"]
    wrong = ra(j, profit="Net profit rose to ₹150 Cr from ₹8,726.60 million in Q1 FY27.")
    assert wrong["EV-RA-02"]["verdict"] == "fail"
    assert ra(j, revenue="Revenue ₹12.5 billion, or ₹125,000 lakh.")["EV-RA-01"]["verdict"] == "pass"


def test_r4_each_amount_checks_against_the_quarter_it_names():
    j = ra_journal()
    assert ra(j, revenue="Revenue of ₹1,250 Cr in Q2 FY27 was up from ₹872.66 Cr in Q1 FY27.")["EV-RA-01"]["verdict"] == "pass"
    r = ra(j, revenue="Revenue of ₹1,250 Cr in Q2 FY27, against ₹900 Cr in Q4 FY26.")
    assert r["EV-RA-01"]["verdict"] == "fail" and r["EV-RA-01"]["detail"]["items"][1]["why"] == "no stored figure for that quarter"
    assert ra(j, revenue="Revenue ₹1,250 Cr, up 25% YoY from ₹1,000 Cr.")["EV-RA-01"]["verdict"] == "pass"   # year-ago
    assert ra(j, revenue="Revenue ₹1,250 Cr, up QoQ from ₹872.66 Cr.")["EV-RA-01"]["verdict"] == "pass"     # previous quarter
    assert ra(j, revenue="Revenue ₹1,250 Cr in Sep 2026 against ₹872.66 Cr in June 2026.")["EV-RA-01"]["verdict"] == "pass"


def test_r4_a_wrong_quarter_label_fails_and_says_which_quarter_the_figure_belongs_to():
    r = ra(ra_journal(), revenue="Revenue reached ₹1,250 Cr in Q2 FY26.")
    item = r["EV-RA-01"]["detail"]["items"][0]
    assert r["EV-RA-01"]["verdict"] == "fail" and "2026-09-30" in item["why"]


def test_r4_no_quarter_named_but_another_stored_quarter_figure_is_not_a_failure():
    r = ra(ra_journal(), revenue="Over four quarters revenue ranged from ₹872.66 Cr to ₹1,250 Cr.")
    assert r["EV-RA-01"]["verdict"] == "pass" and "equals the stored figure of 2026-06-30" in r["EV-RA-01"]["detail"]["items"][0]["why"]


def test_r5_other_income_in_the_revenue_text_is_not_taken_as_revenue():
    r = ra(ra_journal(), revenue="Revenue was ₹1,250 Cr; other income added ₹40 Cr.")
    assert r["EV-RA-01"]["verdict"] == "pass" and len(r["EV-RA-01"]["detail"]["items"]) == 1


def test_r6_net_profit_is_checked_profit_before_tax_is_not_and_a_loss_is_negative():
    j = ra_journal()
    assert ra(j, profit="Net profit ₹150 Cr; PBT ₹999 Cr.")["EV-RA-02"]["verdict"] == "pass"
    assert ra(j, profit="Net profit ₹150 Cr against a net loss of ₹17.4 Cr in Q2 FY26.")["EV-RA-02"]["verdict"] == "pass"
    assert ra(j, profit="Net profit ₹160 Cr.")["EV-RA-02"]["verdict"] == "fail"


def test_r7_eps_matches_to_the_decimals_shown_and_no_eps_is_na():
    j = ra_journal()
    assert ra(j, profit="Net profit ₹150 Cr (EPS ₹4.14), up from ₹87.27 Cr (EPS ₹3.38) in Q1 FY27.")["EV-RA-03"]["verdict"] == "pass"
    assert ra(j, profit="Net profit ₹150 Cr; EPS stood at ₹4.2.")["EV-RA-03"]["verdict"] == "fail"
    assert ra(j, profit="Net profit ₹150 Cr.")["EV-RA-03"]["verdict"] == "na"


def test_r8_ebitda_margin_within_a_tenth_of_a_point_and_changes_are_not_margins():
    j = ra_journal()
    assert ra(j, margins="EBITDA margin expanded by 113 bps QoQ to 29.92% (up from 29.92% in Q1 FY27).")["EV-RA-04"]["verdict"] == "pass"
    assert ra(j, margins="EBITDA margin rose by 2% to 30%.")["EV-RA-04"]["verdict"] == "pass"
    assert ra(j, margins="EBITDA margin was 32.5%.")["EV-RA-04"]["verdict"] == "fail"
    assert ra(j, margins="Margins held.")["EV-RA-04"]["verdict"] == "na"
    no_ebitda = ra_journal(**{"2026-09-30": {"ebitda": None}})
    assert ra(no_ebitda, margins="EBITDA margin was 29.9%.")["EV-RA-04"]["verdict"] == "na"


# ---------------- 3. structure (AE3) ----------------

def sy(j, lines, results_text, end="2026-11-20"):
    data = {"title": "t", "lines": lines, "happened": "", "results": results_text, "management": "", "news": "", "price": "", "watch": ""}
    aid = j.add_analysis("synthesis", "TESTCO", "t", "b", data, "x", "gemini-test", "sy-2", period=end,
                         inputs=["week:2026-11-14..2026-11-20", "articles:0", "filings:0"])
    return evals.check_sy(j, j.analysis(aid), data)


@pytest.mark.parametrize("lines,ok", [(["a b c"] * 3, True), (["word " * 20] * 5, True), (["a"] * 2, False), (["a"] * 6, False),
                                      (["a", "b", "word " * 21], False)])
def test_s1_three_to_five_lines_of_at_most_20_words(lines, ok):
    assert sy(Journal(":memory:"), lines, "None.")["EV-SY-01"]["verdict"] == ("pass" if ok else "fail")


def test_s2_results_figures_in_a_week_without_results_fail():
    j = Journal(":memory:")
    r = sy(j, ["a"] * 3, "Q2 revenue rose 21% to ₹187.86 crore.")
    assert r["EV-SY-02"]["verdict"] == "fail" and "₹187.86 crore" in r["EV-SY-02"]["detail"]["figures"]
    assert sy(j, ["a"] * 3, "No new results this week.")["EV-SY-02"]["verdict"] == "pass"
    row = result("TESTCO", "2026-09-30", 1.0e9, 1.0e8); row["filed_at"] = "2026-11-18T16:00:00"
    j.upsert("results", [row])
    assert sy(j, ["a"] * 3, "Q2 revenue rose 21% to ₹100 crore.")["EV-SY-02"]["verdict"] == "pass"


@pytest.mark.parametrize("summary,ok", [
    (" ".join(["word"] * 29) + " end.", True),
    (" ".join(["word"] * 31), False),
    ("Asian Paints won an order. It is worth ₹40 crore.", False),
    ("Asian Paints won an export order worth ₹1.5 Cr from a U.S. buyer.", True),
])
def test_s3_filing_summary_is_one_sentence_of_at_most_30_words(summary, ok):
    assert evals.check_fs(summary)["EV-FS-01"]["verdict"] == ("pass" if ok else "fail")


@pytest.mark.parametrize("verdict,effects,ok", [
    ("contradicts", ["contradicts", "neutral"], True), ("contradicts", ["supports"], False),
    ("supports", ["supports"], True), ("supports", ["supports", "contradicts"], False),
    ("mixed", ["supports", "contradicts"], True), ("mixed", ["supports"], False),
    ("no_evidence", ["neutral"], True), ("no_evidence", ["supports"], False), ("maybe", [], False),
])
def test_s4_thesis_verdict_agrees_with_the_evidence_effects(verdict, effects, ok):
    assert evals.tc_verdict_ok(verdict, effects) is ok


def thesis(st, j, evidence, verdict="supports"):
    data = {"verdict": verdict, "title": "t", "summary": "s", "evidence": evidence, "watch": "w"}
    aid = j.add_analysis("thesis", "TESTCO", "t", "b", data, "x", "gemini-test", "tc-2", period="2026-11-13",
                         inputs=["reasons:1", "period:2026-11-07..2026-11-13"])
    return evals.check_tc(st, j, j.analysis(aid), data)


def test_s5_an_evidence_point_citing_a_source_kind_with_nothing_in_the_period_fails():
    from .test_synthesis import setup
    st, j = Store(":memory:"), Journal(":memory:")
    ai.ensure(j); setup(st, j)                                       # one filing and two articles in the week, prices
    ok = thesis(st, j, [{"point": "Order win", "source": "filing", "effect": "supports"},
                        {"point": "Coverage", "source": "news", "effect": "supports"}])
    assert ok["EV-TC-01"]["verdict"] == "pass" and ok["EV-TC-02"]["verdict"] == "pass"
    bad = thesis(st, j, [{"point": "Q2 beat", "source": "results", "effect": "supports"}])
    assert bad["EV-TC-02"]["verdict"] == "fail" and bad["EV-TC-02"]["detail"]["points"][0]["source"] == "results"


def test_s6_no_evidence_points_is_na():
    st, j = Store(":memory:"), Journal(":memory:")
    r = thesis(st, j, [], verdict="no_evidence")
    assert r["EV-TC-01"]["verdict"] == "pass" and r["EV-TC-02"]["verdict"] == "na"


# ---------------- 4. wiring ----------------

MV_DOC_URL = "https://docs.example/asianpaint-call.pdf"


def mv_job(st, j, checks_on: bool):
    s = st.settings(); s.ai_checks_enabled = checks_on
    s.ai_limits = {m: [600, 100] for m in s.ai_flash_models + s.ai_lite_models}; st.save_settings(s)
    j.upsert("results", [result("ASIANPAINT", "2026-09-30", 1.88e9, 5.6e8)])
    ai.enqueue(j, "results_analysis", "ASIANPAINT", "2026-09-30")
    out = ai.run(st, j, analyst.HANDLERS, transport=FakeGemini(), sleep=lambda s: None, limit=1)
    job = j.db.execute("SELECT * FROM ai_jobs WHERE kind='results_analysis'").fetchone()
    return out, json.loads(job["result"])


def test_w1_checks_off_by_default_and_nothing_is_checked(env):
    st, j = env
    assert st.settings().ai_checks_enabled is False
    _, res = mv_job(st, j, False)
    assert "checks" not in res and evals.results_for(j, res["analysis"]) == []


def test_w2_checks_on_each_finished_analysis_is_checked_once_and_the_job_says_how_many_failed(env):
    st, j = env
    _, res = mv_job(st, j, True)
    rows = evals.results_for(j, res["analysis"])
    assert {r["eval_id"] for r in rows} == {"EV-RA-01", "EV-RA-02", "EV-RA-03", "EV-RA-04"}
    assert res["checks"] == {"checked": 4, "failed": sum(r["verdict"] == "fail" for r in rows)}
    assert rows[0]["model"] and rows[0]["prompt_version"] == "ra-2" and rows[0]["checker"] == evals.CHECKER


def test_w2_a_filing_summary_is_checked_too():
    j = Journal(":memory:"); ai.ensure(j)
    j.upsert("filings", [{"id": "F9", "symbol": "TESTCO", "cls": "material", "ai_summary": "TESTCO won an order worth ₹40 crore."}])
    out = evals.after_job(None, j, {"kind": "filing_summary", "ref": "F9"}, {"model": "m"})
    assert out == {"checked": 1, "failed": 0} and evals.results_for(j, "filing:F9")[0]["verdict"] == "pass"


def test_w3_a_crashing_check_never_fails_the_analysis_job(env, monkeypatch):
    st, j = env
    monkeypatch.setattr(evals, "check_ra", lambda *a: 1 / 0)
    out, res = mv_job(st, j, True)
    assert out["done"] == 1 and res["checks"]["error"].startswith("ZeroDivisionError")


def test_w4_a_failed_check_adds_one_warning_line_and_none_when_all_pass():
    j = ra_journal()
    data = {"title": "t", "summary_lines": ["x"], "revenue": "Revenue was ₹125 Cr.", "profit": "Net profit ₹150 Cr.", "margins": ""}
    aid = j.add_analysis("results", "TESTCO", "TESTCO Q2", "b", data, "Revenue up", "m", "ra-2", period="2026-09-30")
    evals.check_analysis(None, j, aid)
    line = delivery.analysis_line(dict(j.analysis(aid)), set(), j)
    assert line.count("\n") == 1 and "⚠️ Check: 1 of 1 revenue figures differ from NSE&#x27;s" in line or \
        "⚠️ Check: 1 of 1 revenue figures differ from NSE's" in line
    data["revenue"] = "Revenue was ₹1,250 Cr."
    ok = j.add_analysis("results", "TESTCO", "TESTCO Q2", "b", data, "Revenue up", "m", "ra-2", period="2026-09-30")
    evals.check_analysis(None, j, ok)
    assert "\n" not in delivery.analysis_line(dict(j.analysis(ok)), set(), j)


def test_w4_the_synthesis_block_carries_the_warning():
    st, j = Store(":memory:"), Journal(":memory:")
    data = {"title": "t", "lines": ["only one"], "happened": "", "results": "", "management": "", "news": "", "price": "", "watch": ""}
    aid = j.add_analysis("synthesis", "TESTCO", "t", "b", data, "only one", "m", "sy-2", period="2026-11-20",
                         inputs=["week:2026-11-14..2026-11-20"])
    evals.check_analysis(st, j, aid)
    block = synthesis.block(st, j, dict(j.analysis(aid)), False, "2026-11-14", "2026-11-20")
    assert "⚠️ Check: 1 lines (needs 3 to 5)" in block


def test_w5_full_file_has_an_automatic_checks_section(api):
    c, h = api
    with service.journal() as j:
        data = {"title": "t", "summary_lines": ["x"], "revenue": "Revenue was ₹125 Cr.", "profit": "", "margins": ""}
        j.upsert("results", [result("TESTCO", "2026-09-30", 12_500_000_000, 1.5e9)])
        aid = j.add_analysis("results", "TESTCO", "t", "# body", data, "x", "m", "ra-2", period="2026-09-30")
        evals.check_analysis(None, j, aid)
    doc = service._full_document(f"/full_{aid}")
    text = base64.b64decode(doc["base64"]).decode()
    assert text.startswith("# body") and "## Automatic checks" in text and "| EV-RA-01 | ❌ fail |" in text
    assert "₹125 Cr" in text                                          # the failing item is listed


def test_w6_ai_eval_command_checks_what_is_new_all_rechecks_and_one_shows_details(tmp_path, capsys):
    db, jp = str(tmp_path / "r.db"), str(tmp_path / "journal.db")
    Store(db)
    j = Journal(jp); ai.ensure(j)
    j.upsert("results", [result("TESTCO", "2026-09-30", 12_500_000_000, 1.5e9)])
    data = {"title": "t", "summary_lines": ["x"], "revenue": "Revenue was ₹125 Cr.", "profit": "", "margins": ""}
    aid = j.add_analysis("results", "TESTCO", "t", "b", data, "x", "gemini-x", "ra-2", period="2026-09-30")
    j.close()
    cli.main(["--db", db, "ai-eval"])
    out = capsys.readouterr().out
    assert "checked 1 analysis(es)" in out and "EV-RA-01   gemini-x" in out and f"EV-RA-01   {aid}" in out
    cli.main(["--db", db, "ai-eval"])
    assert "checked 0 analysis(es)" in capsys.readouterr().out
    cli.main(["--db", db, "ai-eval", "--all"])
    assert "checked 1 analysis(es)" in capsys.readouterr().out
    with Journal(jp) as j2:
        assert j2.db.execute("SELECT COUNT(*) FROM ai_checks").fetchone()[0] == 4          # replaced, not added
    cli.main(["--db", db, "ai-eval", "--analysis", aid.lower()])
    out = capsys.readouterr().out
    assert "EV-RA-01  FAIL  1 of 1 revenue figures differ" in out and '"amount": "₹125 Cr"' in out


def test_w6_the_switch_is_changeable_from_the_mac(tmp_path, capsys):
    db = str(tmp_path / "r.db")
    cli.main(["--db", db, "settings", "--ai-checks-enabled", "on"])
    assert Store(db).settings().ai_checks_enabled is True


# ---------------- 5. the P7 fix ----------------

def test_p1_prepare_never_asks_for_a_news_search_for_an_unknown_symbol(api):
    c, h = api
    p = c.post("/synthesis/prepare", headers=h, json={"symbols": ["NOPE", "TESTCO"], "end": "2026-11-14"}).json()
    assert p["ok"] is True and "NOPE" not in p["search"] and p["symbols"] == ["NOPE", "TESTCO"]


def test_p2_run_then_refuses_the_unknown_symbol(api):
    c, h = api
    c.post("/synthesis/prepare", headers=h, json={"symbols": ["NOPE"], "end": "2026-11-14"})
    r = c.post("/synthesis/run", headers=h, json={"symbols": ["NOPE"], "end": "2026-11-14"}).json()
    assert r["ok"] is False and r["reason"] == "unknown_symbol" and r["message"].startswith("I don't know NOPE")
