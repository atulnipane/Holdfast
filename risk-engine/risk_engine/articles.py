"""Stage 6A: download every news article research used, and keep its full text (decisions 6A-7, 6A-8, 2a).

Stock Research sends each article's link, title, site, date and summary to `POST /journal/articles`; this module
downloads the page and stores the whole article. Outcomes are recorded per article, so nothing fails silently:

  ok          text stored (`words` says how much: a paywall teaser shows up as a short article)
  blocked     the site refused us (401/402/403/407/429/451, or an "access denied" / robot-check page)
  not_found   the page is gone (404/410)
  empty       the page loaded but no article text could be found (fewer than `article_min_words` words)
  not_article the link is not a web page or PDF (an image, a video...)
  failed      a temporary problem (timeout, network, 5xx): retried on later runs up to `article_max_attempts`

PDF links are read with the same extractor as filing documents. Nothing here logs page contents.
"""
from __future__ import annotations

import gzip
import logging
import time
import urllib.error
import urllib.request
import zlib
from typing import Callable

from .journal import Journal

log = logging.getLogger("risk_engine.articles")

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
MAX_BYTES = 8_000_000                               # larger responses are cut off (a news page is far smaller)
BLOCKED = {401, 402, 403, 407, 429, 451}
GONE = {404, 410}
BLOCK_MARKERS = ("access denied", "are you a robot", "verify you are human", "captcha", "request blocked",
                 "attention required", "enable javascript and cookies to continue", "unusual traffic")


def default_opener(url: str, timeout: float) -> tuple[int, dict, bytes, str]:
    """(status, lower-case headers, body, final URL). HTTP errors return their status; network errors raise OSError."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/pdf;q=0.9,*/*;q=0.8",
                                               "Accept-Language": "en-IN,en;q=0.9", "Accept-Encoding": "gzip, deflate"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(MAX_BYTES)
            headers = {k.lower(): v for k, v in r.headers.items()}
            return r.status, headers, body, r.geturl()
    except urllib.error.HTTPError as e:
        try:
            return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read(200_000), url
        finally:
            e.close()


def _decompress(headers: dict, body: bytes) -> bytes:
    enc = (headers.get("content-encoding") or "").lower()
    try:
        return gzip.decompress(body) if enc == "gzip" else zlib.decompress(body) if enc == "deflate" else body
    except (OSError, zlib.error):
        return body


def extract_html(body: bytes, url: str) -> dict:
    """{'text', 'title', 'site', 'published'} from a web page. Text is the whole article, without menus and footers."""
    import trafilatura
    doc = trafilatura.bare_extraction(body, url=url, with_metadata=True, include_comments=False, include_tables=True,
                                      favor_recall=True)
    if doc is None:
        return {"text": ""}
    d = doc.as_dict() if hasattr(doc, "as_dict") else dict(doc)
    return {"text": (d.get("text") or "").strip(), "title": d.get("title") or "", "site": d.get("sitename") or d.get("hostname") or "",
            "published": d.get("date") or ""}


def looks_blocked(body: bytes) -> bool:
    head = body[:20_000].decode("utf-8", "ignore").lower()
    return any(m in head for m in BLOCK_MARKERS)


def fetch_one(journal: Journal, row: dict, timeout: float, opener: Callable | None = None, min_words: int = 50) -> str:
    """Download one article and record the outcome. Returns the status written."""
    aid, url = row["id"], row["url"]
    opener = opener or default_opener                               # looked up at call time (tests replace it)
    try:
        status, headers, body, final = opener(url, timeout)
    except (OSError, TimeoutError, ValueError) as e:              # network trouble, bad URL: temporary (bad URLs give up later)
        journal.set_article_download(aid, "failed", f"{type(e).__name__}")
        return "failed"
    if status in BLOCKED:
        journal.set_article_download(aid, "blocked", f"HTTP {status}")
        return "blocked"
    if status in GONE:
        journal.set_article_download(aid, "not_found", f"HTTP {status}")
        return "not_found"
    if status >= 500 or status in (408,):
        journal.set_article_download(aid, "failed", f"HTTP {status}")
        return "failed"
    if status >= 400:
        journal.set_article_download(aid, "not_found", f"HTTP {status}")
        return "not_found"
    body = _decompress(headers, body)
    ctype = (headers.get("content-type") or "").lower()
    if "pdf" in ctype or body[:5] == b"%PDF-":
        from .documents import DocumentError, extract_pages, join_pages
        try:
            text = join_pages(extract_pages(body)).strip()
        except DocumentError as e:
            journal.set_article_download(aid, "empty", f"PDF: {e}")
            return "empty"
        if not text:
            journal.set_article_download(aid, "empty", "PDF without a text layer")
            return "empty"
        journal.set_article_download(aid, "ok", "PDF", text=text)
        return "ok"
    if ctype and not any(t in ctype for t in ("html", "xml", "text/plain")):
        journal.set_article_download(aid, "not_article", f"content type {ctype.split(';')[0]}")
        return "not_article"
    try:
        found = extract_html(body, final or url)
    except Exception as e:                                         # a page the extractor cannot parse
        journal.set_article_download(aid, "empty", f"could not read the page ({type(e).__name__})")
        return "empty"
    words = len(found["text"].split())
    # The extractor is lenient: a short "Access Denied" page or a bare menu can come back as "text". Short results are
    # therefore checked for block-page wording first, and anything under `min_words` counts as no article at all.
    if words < 200 and looks_blocked(body):
        journal.set_article_download(aid, "blocked", "robot check or access-denied page")
        return "blocked"
    if words < min_words:
        journal.set_article_download(aid, "empty", f"no article text found on the page ({words} words)")
        return "empty"
    journal.set_article_download(aid, "ok", "", text=found["text"], extra=found)
    return "ok"


def run(journal: Journal, settings, limit: int = 100, opener: Callable | None = None,
        sleep: Callable[[float], None] = time.sleep) -> dict:
    """Download queued articles (oldest first), politely, one at a time. Returns counts per outcome."""
    rows = journal.articles_to_download(settings.article_max_attempts, limit)
    counts: dict[str, int] = {}
    for i, row in enumerate(rows):
        if i:
            sleep(settings.article_pause)
        status = fetch_one(journal, row, settings.article_timeout, opener, settings.article_min_words)
        counts[status] = counts.get(status, 0) + 1
    left = len(journal.articles_to_download(settings.article_max_attempts, 100_000))
    if counts.get("blocked") or counts.get("failed"):
        log.warning("article downloads: %s", counts)
    return {"processed": len(rows), "outcomes": counts, "still_queued": left}
