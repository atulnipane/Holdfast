"""Stage 6A: Telegram history import (synthetic export with the real structure; no personal data)."""
import json
from pathlib import Path

from risk_engine.journal import Journal
from risk_engine.telegram_import import classify, find_symbols, import_export, load_export

F = Path(__file__).parent / "fixtures" / "telegram"
KNOWN = {"ASIANPAINT", "HINDUNILVR", "ETERNAL", "BRITANNIA"}


def test_html_export_senders_dates_and_kinds():
    rows = load_export(F / "messages.html")
    assert [r["id"] for r in rows] == ["101", "102", "103", "104", "105", "106"]
    assert rows[1]["sender"] == "Bot Name" and rows[3]["sender"] == "Your Name"          # joined messages inherit the sender
    assert rows[0]["text"].endswith("& falling") and "\n" in rows[0]["text"]               # entities and line breaks
    assert rows[4]["date"] == "2026-11-10T16:21:00"                                        # timezone suffix tolerated
    j = Journal(":memory:")
    r = import_export(j, F / "messages.html", KNOWN)
    assert r["bot"] == "Bot Name" and r["added"] == 6
    assert r["kinds"] == {"alert": 1, "eod": 1, "command": 1, "you": 1, "research": 1, "watchlist": 1}
    assert [m["kind"] for m in j.messages(symbol="ETERNAL")] == ["alert"]                  # ETERNAL-BE → ETERNAL
    assert {m["kind"] for m in j.messages(symbol="ASIANPAINT")} == {"eod", "command", "research"}
    assert import_export(j, F / "messages.html", KNOWN)["added"] == 0                     # idempotent


def test_json_export_and_live_dedupe(tmp_path):
    data = {"messages": [
        {"id": 7, "type": "message", "date": "2026-11-12T16:15:03", "from": "Bot",
         "text": ["🛡 Stop check · 12 Nov 2026\n", {"type": "bold", "text": "ASIANPAINT"}, " raise trigger"]},
        {"id": 8, "type": "service", "date": "2026-11-12T16:16:00", "text": ""},
        {"id": 9, "type": "message", "date": "2026-11-12T16:17:00", "from": "Me", "text": "/risk"}]}
    p = tmp_path / "result.json"; p.write_text(json.dumps(data))
    j = Journal(":memory:")
    r = import_export(j, tmp_path, KNOWN)
    assert r["read"] == 2 and r["added"] == 2 and r["skipped"] == 0 and r["skipped_overlap"] == 0
    again = import_export(j, tmp_path, KNOWN)                                   # the same export twice: IDs match
    assert again["added"] == 0 and again["skipped"] == 2
    live = Journal(":memory:")                                                  # live logging started at 16:16
    live.add_message("🛡 Stop check · 12 Nov 2026 ASIANPAINT raise", "2026-11-12T16:16:00", "stop_check", "stop_check")
    r = import_export(live, tmp_path, KNOWN)
    assert r["added"] == 1 and r["skipped_overlap"] == 1 and r["first_live"] == "2026-11-12T16:16:00"   # 16:17 /risk skipped


def test_classify_and_symbols():
    assert classify("🗓️ Multi-day drop alert (≥15% over 5 days)")[0] == "multiday_alert"
    assert classify("⚠️ Stop check failed: 401")[0] == "stop_check"
    assert classify("🗓 Weekly review · 20 Nov 2026")[0] == "review"
    assert classify("❌ Kite login did not complete")[0] == "login"
    assert classify("random words")[0] == "other"
    assert find_symbols("ASIANPAINT up, ETERNAL-BE down, ABC flat", {"ASIANPAINT", "ETERNAL"}) == ["ASIANPAINT", "ETERNAL"]


def _html_msg(mid, sender, when, text_html):
    return (f'<div class="message default clearfix" id="message{mid}">\n<div class="from_name">{sender}</div>\n'
            f'<div class="body"><div class="pull_right date details" title="{when}">x</div>\n'
            f'<div class="text">{text_html}</div>\n</div></div>\n')


def test_links_survive_the_html_and_json_imports(tmp_path):
    folder = tmp_path / "ChatExport"
    folder.mkdir()
    link = '📰 Stock news · ASIANPAINT<br><a href="https://news.example.com/asianpaint?x=1&amp;y=2">Asian Paints wins order</a>'
    (folder / "messages.html").write_text("<html>" + _html_msg(1, "Bot", "10 November 2026, 09:00:00", link)
                                          + _html_msg(2, "Me", "10 November 2026, 09:01:00", "/news ASIANPAINT") + "</html>")
    (folder / "messages2.html").write_text("<html>" + _html_msg(3, "Bot", "11 November 2026, 09:00:00", "⚠️ Kite alerts<br>ASIANPAINT −4%")
                                           + "</html>")
    j = Journal(":memory:")
    r = import_export(j, folder, KNOWN)                                     # the whole folder: every messages*.html file
    assert r["read"] == 3 and r["added"] == 3
    news = next(m for m in j.messages() if m["kind"] == "news")
    assert news["text"] == "📰 Stock news · ASIANPAINT\nAsian Paints wins order (https://news.example.com/asianpaint?x=1&y=2)"
    assert 'href="https://news.example.com/asianpaint?x=1&amp;y=2"' in news["html"]
    data = {"messages": [{"id": 5, "type": "message", "date": "2026-11-12T10:00:00", "from": "Bot",
                          "text": ["📰 Stock news · ASIANPAINT\n", {"type": "text_link", "text": "Order win", "href": "https://e.com/a"},
                                   " · ", {"type": "link", "text": "https://e.com/b"}]}]}
    (tmp_path / "result.json").write_text(json.dumps(data))
    j2 = Journal(":memory:")
    import_export(j2, tmp_path / "result.json", KNOWN)
    m = j2.messages()[0]
    assert m["text"] == "📰 Stock news · ASIANPAINT\nOrder win (https://e.com/a) · https://e.com/b"
    assert m["html"].count("<a href=") == 2
