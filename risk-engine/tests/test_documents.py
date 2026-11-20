"""Stage 6B/6C documents: PDF text per page, unreadable (scanned) PDFs, and the download service. Offline."""
import io

import pytest
from pypdf import PdfReader, PdfWriter

from risk_engine import nse
from risk_engine.documents import (DocumentError, DocumentService, document_kind, extract_pages, join_pages,
                                   page_slice, split_pages)
from risk_engine.journal import Journal

from .pdfmaker import make_pdf

WORDS = " ".join(["utilisation", "improved", "across", "the", "new", "plant"] * 12)      # ~72 words a page


def test_extracts_text_per_page_in_order():
    pages = extract_pages(make_pdf([f"Cover letter\nTranscript of the call", f"Page two. {WORDS}", "Margin guidance: 18 percent (see slide)"]))
    assert len(pages) == 3
    assert "Transcript of the call" in pages[0] and "utilisation improved" in pages[1]
    assert "18 percent (see slide)" in pages[2]                      # parentheses survive


def test_page_markers_and_slices():
    text = join_pages(["one", "two words", "three"])
    assert split_pages(text) == ["one", "two words", "three"] and split_pages("") == []
    assert page_slice(text, 2) == "[page 2]\ntwo words"
    assert page_slice(text, 2, 9) == "[page 2]\ntwo words\n\n[page 3]\nthree"          # clipped at the last page


def test_garbage_and_non_pdf_raise_document_error():
    for bad in (b"<html>Access Denied</html>", b"", b"%PDF-1.4\nnot really a pdf"):
        with pytest.raises(DocumentError):
            extract_pages(bad)


def test_password_protected_pdf_is_reported():
    w = PdfWriter()
    w.append(PdfReader(io.BytesIO(make_pdf(["secret"]))))
    w.encrypt("pw")
    buf = io.BytesIO(); w.write(buf)
    with pytest.raises(DocumentError, match="password"):
        extract_pages(buf.getvalue())


def test_document_kind_mapping():
    k = lambda cls, sub: document_kind({"cls": cls, "subject": sub})
    assert k("call", "transcript") == "transcript" and k("call", "presentation") == "presentation"
    assert k("call", "recording") is None and k("call", "schedule") is None
    assert k("results", "results") == "results_pdf" and k("material", "regulatory") == "filing"
    assert k("ownership", "disclosure") is None and k("routine", "other") is None


# ---------- the service ----------

class FakePDFs:
    """NSEClient.file() stand-in: url -> bytes (or an exception to raise)."""
    def __init__(self, files): self.files, self.calls = files, []
    def file(self, url):
        self.calls.append(url)
        v = self.files[url]
        if isinstance(v, Exception):
            raise v
        return v


def seed(j, rows):
    base = {"isin": "", "exchange": "NSE", "category": "", "summary": "", "nse_summary": None,
            "filed_at": "2026-11-12T10:00:00", "xbrl_url": "", "material": 1}
    j.upsert("filings", [{**base, **r} for r in rows], keep=())


def test_collect_stores_readable_and_marks_scanned_unreadable():
    j = Journal(":memory:")
    seed(j, [
        {"id": "F1", "symbol": "HINDUNILVR", "cls": "call", "subject": "transcript", "pdf_url": "https://x/t.pdf", "filed_at": "2026-11-12T10:00:00"},
        {"id": "F2", "symbol": "HINDUNILVR", "cls": "call", "subject": "presentation", "pdf_url": "https://x/p.pdf", "filed_at": "2026-11-05T10:00:00"},
        {"id": "F3", "symbol": "ASIANPAINT", "cls": "results", "subject": "results", "pdf_url": "https://x/r.pdf", "filed_at": "2026-11-11T10:00:00"},
        {"id": "F4", "symbol": "ASIANPAINT", "cls": "material", "subject": "material", "pdf_url": "https://x/m.pdf"},       # not a default kind
        {"id": "F5", "symbol": "ASIANPAINT", "cls": "call", "subject": "recording", "pdf_url": "https://x/a.pdf"},          # audio notice
        {"id": "F6", "symbol": "ASIANPAINT", "cls": "results", "subject": "results", "pdf_url": ""},                         # no PDF
    ])
    pdfs = FakePDFs({"https://x/t.pdf": make_pdf(["Cover", f"Q&A {WORDS}", f"Close {WORDS}"]),
                     "https://x/p.pdf": make_pdf(["", "", ""]),                                                       # scanned: no text layer
                     "https://x/r.pdf": make_pdf([f"Results {WORDS}"])})
    out = DocumentService(j, pdfs).collect()
    assert out["fetched"] == 3 and out["unreadable"] == ["https://x/p.pdf"] and out["errors"] == []
    assert sorted(pdfs.calls) == ["https://x/p.pdf", "https://x/r.pdf", "https://x/t.pdf"]
    t = j.document("https://x/t.pdf")
    assert t["pages"] == 3 and t["kind"] == "transcript" and t["filing_id"] == "F1" and t["symbol"] == "HINDUNILVR"
    assert t["readable"] == 1 and t["words"] >= 90
    assert "Q&A utilisation" in split_pages(t["text"])[1]
    assert j.document("https://x/p.pdf")["readable"] == 0                          # kept, marked not analysable
    again = DocumentService(j, pdfs).collect()
    assert again["fetched"] == 0 and len(pdfs.calls) == 3                          # nothing is fetched twice


def test_readability_threshold_treats_a_cover_letter_only_pdf_as_readable_text():
    j = Journal(":memory:")
    seed(j, [{"id": "F1", "symbol": "A", "cls": "call", "subject": "transcript", "pdf_url": "https://x/t.pdf"}])
    DocumentService(j, FakePDFs({"https://x/t.pdf": make_pdf([WORDS, WORDS])})).collect()
    d = j.document("https://x/t.pdf")
    assert d["readable"] == 1 and d["words"] >= 120


def test_download_errors_are_reported_and_retried_later_corrupt_files_are_not():
    j = Journal(":memory:")
    seed(j, [{"id": "F1", "symbol": "A", "cls": "call", "subject": "transcript", "pdf_url": "https://x/a.pdf", "filed_at": "2026-11-12"},
             {"id": "F2", "symbol": "A", "cls": "call", "subject": "transcript", "pdf_url": "https://x/b.pdf", "filed_at": "2026-11-11"},
             {"id": "F3", "symbol": "A", "cls": "call", "subject": "transcript", "pdf_url": "https://x/c.pdf", "filed_at": "2026-11-10"}])
    pdfs = FakePDFs({"https://x/a.pdf": nse.NSEError("a.pdf: HTTP 500"), "https://x/b.pdf": b"<html>oops</html>",
                     "https://x/c.pdf": make_pdf([WORDS])})
    out = DocumentService(j, pdfs).collect()
    assert out["fetched"] == 2 and [e["url"] for e in out["errors"]] == ["https://x/a.pdf"]
    assert j.document("https://x/a.pdf") is None                                   # transient: retried next run
    assert j.document("https://x/b.pdf")["readable"] == 0                          # corrupt: recorded, not retried
    pdfs.files["https://x/a.pdf"] = make_pdf([WORDS])
    assert DocumentService(j, pdfs).collect()["fetched"] == 1


def test_access_denied_stops_the_run_and_limit_leaves_a_remainder():
    j = Journal(":memory:")
    seed(j, [{"id": f"F{i}", "symbol": "A", "cls": "call", "subject": "transcript", "pdf_url": f"https://x/{i}.pdf",
              "filed_at": f"2026-11-{10 + i:02d}"} for i in range(4)])
    denied = FakePDFs({f"https://x/{i}.pdf": nse.NSEError(f"{i}.pdf: access denied") for i in range(4)})
    out = DocumentService(j, denied).collect()
    assert len(denied.calls) == 1 and len(out["errors"]) == 1                      # stopped after the first refusal
    ok = FakePDFs({f"https://x/{i}.pdf": make_pdf([WORDS]) for i in range(4)})
    out = DocumentService(j, ok).collect(limit=3)
    assert out["fetched"] == 3 and out["remaining"] == 1
    assert ok.calls[0] == "https://x/3.pdf"                                        # newest first


# ---------- endpoints and CLI ----------

def _app(tmp_path, monkeypatch, files):
    from fastapi.testclient import TestClient

    import risk_engine.service as service
    monkeypatch.setattr(service, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(service, "ENGINE_KEY", "secret")
    monkeypatch.setattr(nse, "NSEClient", lambda *a, **k: FakePDFs(files))
    seed(service.journal(), [{"id": f"F{i}", "symbol": "ASIANPAINT", "cls": "call", "subject": "transcript",
                              "pdf_url": f"https://x/{i}.pdf", "filed_at": f"2026-11-{10 + i:02d}"} for i in range(3)])
    return service, TestClient(service.app), {"X-Engine-Key": "secret"}


def test_collect_endpoint_switch_limit_and_auth(tmp_path, monkeypatch):
    service, c, h = _app(tmp_path, monkeypatch, {f"https://x/{i}.pdf": make_pdf([WORDS]) for i in range(3)})
    assert c.post("/documents/collect").status_code == 401
    assert c.post("/documents/collect", headers=h).json()["reason"] == "disabled"
    st = service.store(); s = st.settings(); s.filings_enabled = True; st.save_settings(s)
    r = c.post("/documents/collect?limit=2&symbol=asianpaint", headers=h).json()
    assert r["ok"] and r["fetched"] == 2 and r["remaining"] == 1
    assert c.post("/documents/collect", headers=h).json()["fetched"] == 1


def test_collect_cli_prints_a_summary(tmp_path, monkeypatch, capsys):
    from risk_engine import cli
    service, _, _ = _app(tmp_path, monkeypatch, {f"https://x/{i}.pdf": make_pdf([WORDS]) for i in range(3)})
    cli.main(["--db", str(tmp_path / "t.db"), "documents-collect", "--limit", "5"])
    out = capsys.readouterr().out
    assert "fetched 3" in out and "3 documents, 3 readable" in out
