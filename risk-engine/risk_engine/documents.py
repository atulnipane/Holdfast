"""Source documents for Stage 6C: transcripts, presentations, results and material-filing PDFs.

Text is extracted with pypdf and stored one string per document, pages separated by a form feed (\\f), so a
point can be cited as "p. 4" (the PDF's own page number, counting the cover letter). Scanned PDFs have no text
layer: they are stored as unreadable (link kept, "not analysable") and never fetched again.
"""
from __future__ import annotations

import io
from typing import Callable

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from . import nse
from .journal import Journal

MAX_BYTES = 30_000_000          # skip anything bigger (annual reports etc.)
KINDS = {                       # (filing class, subtype) -> document kind
    ("call", "transcript"): "transcript", ("call", "presentation"): "presentation",
    ("call", "recording"): None, ("call", "schedule"): None,
    ("results", None): "results_pdf", ("material", None): "filing",
}
DEFAULT_KINDS = ("transcript", "presentation", "results_pdf")


class DocumentError(Exception):
    pass


def extract_pages(pdf: bytes) -> list[str]:
    """One text string per page (empty for pages with no text layer). Raises DocumentError for unusable files."""
    if not pdf[:1024].lstrip().startswith(b"%PDF"):
        raise DocumentError("not a PDF")
    try:
        reader = PdfReader(io.BytesIO(pdf))
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentError("password protected")
        out = []
        for page in reader.pages:
            try:
                out.append((page.extract_text() or "").strip())
            except Exception:                               # one bad page must not lose the rest
                out.append("")
        return out
    except DocumentError:
        raise
    except (PyPdfError, ValueError, KeyError, RecursionError, OSError) as e:
        raise DocumentError(f"cannot read PDF: {type(e).__name__}") from None


def join_pages(pages: list[str]) -> str:
    return "\f".join(pages)


def split_pages(text: str) -> list[str]:
    return text.split("\f") if text else []


def page_slice(text: str, first: int, last: int | None = None) -> str:
    """Pages first..last (1-based, inclusive) with a visible marker, the form the analyses cite."""
    pages = split_pages(text)
    last = last or first
    return "\n\n".join(f"[page {i}]\n{pages[i - 1]}" for i in range(first, min(last, len(pages)) + 1))


def document_kind(filing: dict) -> str | None:
    cls, sub = filing.get("cls"), filing.get("subject")
    return KINDS.get((cls, sub)) or KINDS.get((cls, None))


class DocumentService:
    def __init__(self, journal: Journal, client: nse.NSEClient | None = None, log: Callable[[str], None] | None = None):
        self.j = journal
        self.client = client or nse.NSEClient()
        self.log = log or (lambda m: None)

    def candidates(self, symbol: str | None = None, kinds: tuple[str, ...] = DEFAULT_KINDS, limit: int = 25) -> list[dict]:
        """Filings with a PDF of a wanted kind that is not stored yet, newest first."""
        rows = self.j.filings(symbol=symbol, limit=5000)
        have = {r["url"] for r in self.j.db.execute("SELECT url FROM documents")}
        out = []
        for f in rows:
            kind = document_kind(f)
            url = f.get("pdf_url") or ""
            if kind in kinds and url.lower().split("?")[0].endswith(".pdf") and url not in have:
                out.append({**f, "kind": kind})
        return out[:limit]

    def fetch_one(self, url: str, symbol: str, kind: str, filing_id: str = "") -> dict:
        """Download, extract and store one PDF. Returns {url, pages, words, readable} or {url, error}."""
        try:
            data = self.client.file(url)
        except nse.NSEError as e:
            return {"url": url, "error": str(e)}               # not stored: a later run retries
        if len(data) > MAX_BYTES:
            self.j.add_document(url, symbol, kind, "", 0, filing_id)
            return {"url": url, "pages": 0, "words": 0, "readable": False, "note": "too large"}
        try:
            pages = extract_pages(data)
        except DocumentError as e:
            self.j.add_document(url, symbol, kind, "", 0, filing_id)    # permanently unusable: don't refetch
            return {"url": url, "pages": 0, "words": 0, "readable": False, "note": str(e)}
        self.j.add_document(url, symbol, kind, join_pages(pages), len(pages), filing_id)
        d = self.j.document(url)
        return {"url": url, "pages": d["pages"], "words": d["words"], "readable": bool(d["readable"])}

    def collect(self, symbol: str | None = None, kinds: tuple[str, ...] = DEFAULT_KINDS, limit: int = 25) -> dict:
        out = {"fetched": 0, "unreadable": [], "errors": [], "remaining": 0}
        todo = self.candidates(symbol, kinds, limit=10_000)
        out["remaining"] = max(len(todo) - limit, 0)
        for f in todo[:limit]:
            r = self.fetch_one(f["pdf_url"], f["symbol"], f["kind"], f["id"])
            if "error" in r:
                out["errors"].append(r)
                if "access denied" in r["error"]:
                    break                                       # NSE is refusing: stop politely
                continue
            out["fetched"] += 1
            if not r["readable"]:
                out["unreadable"].append(r["url"])
        return out
