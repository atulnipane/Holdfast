"""Stage 6A: full-text article archive. Every outcome is recorded; nothing is cut; nothing touches the network."""
import gzip
import time

import pytest

from risk_engine import articles, capture
from risk_engine.journal import Journal
from risk_engine.models import Settings

from .pdfmaker import make_pdf

PARA = ("Asian Paints Ltd said on Thursday it had won an export order worth forty crore rupees from a European health agency, "
        "its largest so far, and expects to execute it over the next two quarters from its Nashik plant.")


def page(paragraphs: int, title="ASIANPAINT wins export order", site="Example News") -> bytes:
    body = "".join(f"<p>{PARA} Paragraph {i}.</p>" for i in range(paragraphs))
    return (f'<html><head><title>{title} - {site}</title><meta property="og:site_name" content="{site}">'
            f'<meta property="article:published_time" content="2026-11-12T08:30:00+05:30"></head><body>'
            f'<nav>Home | Markets | Login</nav><article><h1>{title}</h1>{body}</article>'
            f'<footer>Copyright {site}. Privacy policy.</footer></body></html>').encode()


HTML = {"content-type": "text/html; charset=utf-8"}


class Web:
    """Fake network: url -> (status, headers, body) or an exception; records calls."""
    def __init__(self, pages): self.pages, self.calls = pages, []
    def __call__(self, url, timeout):
        self.calls.append(url)
        v = self.pages[url]
        if isinstance(v, Exception):
            raise v
        status, headers, body = v
        return status, headers, body, url


def queued(*urls, **extra):
    j = Journal(":memory:")
    capture.add_articles(j, [{"symbol": "ASIANPAINT", "url": u, "summary": "short summary", **extra} for u in urls])
    return j


def by_url(j):
    return {a["url"]: a for a in j.articles("ASIANPAINT")}


def test_a_long_article_is_stored_in_full_with_its_details():
    j = queued("https://e.com/a")
    out = articles.run(j, Settings(), opener=Web({"https://e.com/a": (200, HTML, page(40))}), sleep=lambda s: None)
    a = by_url(j)["https://e.com/a"]
    assert out == {"processed": 1, "outcomes": {"ok": 1}, "still_queued": 0}
    assert a["fetch_status"] == "ok" and a["words"] > 1400 and a["text"].count("Paragraph") == 40     # all 40, nothing cut
    assert "Home | Markets" not in a["text"] and "Privacy policy" not in a["text"]                    # menus and footers dropped
    assert a["title"] == "ASIANPAINT wins export order" and a["site"] == "Example News" and a["published"] == "2026-11-12"
    assert a["summary"] == "short summary" and a["attempts"] == 1 and a["downloaded_at"]


def test_details_sent_by_research_are_not_overwritten():
    j = queued("https://e.com/a", title="Title from research", site="ET", published="2026-11-11")
    articles.run(j, Settings(), opener=Web({"https://e.com/a": (200, HTML, page(3))}), sleep=lambda s: None)
    a = by_url(j)["https://e.com/a"]
    assert (a["title"], a["site"], a["published"]) == ("Title from research", "ET", "2026-11-11")


def test_every_failure_is_recorded_with_its_reason():
    web = Web({"https://e.com/blocked": (403, HTML, b"Forbidden"), "https://e.com/limit": (429, HTML, b""),
               "https://e.com/robot": (200, HTML, b"<html><body><h1>Access Denied</h1><p>You don't have permission.</p></body></html>"),
               "https://e.com/gone": (404, HTML, b""), "https://e.com/menu": (200, HTML, b"<html><body><nav>Home</nav></body></html>"),
               "https://e.com/img": (200, {"content-type": "image/jpeg"}, b"\xff\xd8\xff"),
               "https://e.com/down": (503, HTML, b""), "https://e.com/net": ConnectionResetError("reset")})
    j = queued(*web.pages)
    out = articles.run(j, Settings(), opener=web, sleep=lambda s: None)
    got = {u.rsplit("/", 1)[1]: (a["fetch_status"], a["fetch_note"]) for u, a in by_url(j).items()}
    assert got["blocked"] == ("blocked", "HTTP 403") and got["limit"] == ("blocked", "HTTP 429")
    assert got["robot"] == ("blocked", "robot check or access-denied page")
    assert got["gone"] == ("not_found", "HTTP 404") and got["menu"][0] == "empty" and got["img"][0] == "not_article"
    assert got["down"] == ("failed", "HTTP 503") and got["net"] == ("failed", "ConnectionResetError")
    assert out["outcomes"] == {"blocked": 3, "not_found": 1, "empty": 1, "not_article": 1, "failed": 2} and out["still_queued"] == 2


def test_temporary_failures_are_retried_up_to_the_limit_then_left_alone():
    web = Web({"https://e.com/down": (503, HTML, b""), "https://e.com/fine": (200, HTML, page(2))})
    j = queued(*web.pages)
    s = Settings(article_max_attempts=3)
    articles.run(j, s, opener=web, sleep=lambda x: None)                    # attempt 1: down fails, fine ok
    articles.run(j, s, opener=web, sleep=lambda x: None)                    # attempt 2: only the failed one again
    web.pages["https://e.com/down"] = (200, HTML, page(2))                  # the site recovers
    out = articles.run(j, s, opener=web, sleep=lambda x: None)              # attempt 3 succeeds
    assert web.calls.count("https://e.com/fine") == 1 and web.calls.count("https://e.com/down") == 3
    assert by_url(j)["https://e.com/down"]["fetch_status"] == "ok" and out["still_queued"] == 0
    j2 = queued("https://e.com/x")
    web2 = Web({"https://e.com/x": (503, HTML, b"")})
    for _ in range(5):
        articles.run(j2, s, opener=web2, sleep=lambda x: None)
    assert len(web2.calls) == 3 and by_url(j2)["https://e.com/x"]["attempts"] == 3          # gives up after the limit


def test_blocked_and_missing_pages_are_not_retried():
    web = Web({"https://e.com/b": (403, HTML, b""), "https://e.com/g": (404, HTML, b"")})
    j = queued(*web.pages)
    for _ in range(3):
        articles.run(j, Settings(), opener=web, sleep=lambda x: None)
    assert len(web.calls) == 2


def test_a_short_real_article_is_kept_and_the_minimum_is_a_setting():
    j = queued("https://e.com/s")
    web = Web({"https://e.com/s": (200, HTML, page(2))})                            # about 80 words
    articles.run(j, Settings(article_min_words=200), opener=web, sleep=lambda x: None)
    assert by_url(j)["https://e.com/s"]["fetch_status"] == "empty"
    j2 = queued("https://e.com/s")
    articles.run(j2, Settings(), opener=web, sleep=lambda x: None)                  # default 50: kept
    assert by_url(j2)["https://e.com/s"]["fetch_status"] == "ok"


def test_pdf_links_compressed_pages_and_the_pause_between_downloads():
    pdf = make_pdf(["Annual report extract " + PARA, PARA])
    gz = gzip.compress(page(3))
    web = Web({"https://e.com/r.pdf": (200, {"content-type": "application/pdf"}, pdf),
               "https://e.com/gz": (200, {**HTML, "content-encoding": "gzip"}, gz),
               "https://e.com/scan.pdf": (200, {"content-type": "application/pdf"}, make_pdf(["", ""]))})
    j = queued(*web.pages)
    pauses = []
    articles.run(j, Settings(article_pause=1.5), opener=web, sleep=pauses.append)
    got = by_url(j)
    assert got["https://e.com/r.pdf"]["fetch_status"] == "ok" and "Annual report extract" in got["https://e.com/r.pdf"]["text"]
    assert got["https://e.com/gz"]["fetch_status"] == "ok" and "Paragraph 2" in got["https://e.com/gz"]["text"]
    assert got["https://e.com/scan.pdf"]["fetch_status"] == "empty"
    assert pauses == [1.5, 1.5]                                             # polite: a pause between downloads, not before the first


def test_the_real_opener_reads_a_local_page_and_reports_http_errors():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/ok":
                body = gzip.compress(page(2))
                self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Encoding", "gzip")
            else:
                body = b"nope"
                self.send_response(403); self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_port}"
        j = queued(f"{base}/ok", f"{base}/no")
        out = articles.run(j, Settings(article_timeout=5), sleep=lambda s: None)      # the real network code
        assert out["outcomes"] == {"ok": 1, "blocked": 1}
    finally:
        srv.shutdown()


def test_cli_articles_fetch(tmp_path, capsys, monkeypatch):
    from risk_engine import cli
    db = tmp_path / "r.db"
    j = Journal(tmp_path / "journal.db")
    capture.add_articles(j, [{"symbol": "ASIANPAINT", "url": "https://e.com/b"}])
    monkeypatch.setattr(articles, "default_opener", Web({"https://e.com/b": (403, HTML, b"")}))
    cli.main(["--db", str(db), "articles-fetch"])
    out = capsys.readouterr().out
    assert "outcomes {'blocked': 1}" in out and "blocked  ASIANPAINT" in out and "HTTP 403" in out
    cli.main(["--db", str(db), "journal-info"])
    assert "article downloads  blocked 1" in capsys.readouterr().out
