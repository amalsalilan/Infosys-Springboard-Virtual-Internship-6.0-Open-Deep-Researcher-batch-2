import io

import pytest
from pypdf import PdfWriter

from app import documents, ocr
from app.config import settings
from app.synthetic import make_image, make_pdf

ALL = ["pdf", "png", "jpg"]


def test_valid_pdf_accepted_and_hashed():
    r = documents.inspect(make_pdf(["Institution Name: X"]), "a.pdf", "application/pdf", ALL)
    assert r.status == "accepted" and r.pages == 1 and len(r.sha256) == 64


@pytest.mark.parametrize("data,name,declared,msg", [
    (b"MZ\x90\x00", "evil.exe", None, "Unsupported"),
    (b"not a pdf", "x.pdf", "application/pdf", "magic"),
    (b"%PDF-1.4", "x.pdf", "text/html", "Declared"),
    (b"", "x.pdf", None, "Empty"),
])
def test_rejections(data, name, declared, msg):
    with pytest.raises(documents.IntakeRejected, match=msg):
        documents.inspect(data, name, declared, ALL)


def test_oversize_rejected(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_bytes", 100)
    with pytest.raises(documents.IntakeRejected, match="exceeds"):
        documents.inspect(b"%PDF-" + b"0" * 200, "x.pdf", None, ALL)


def test_format_not_accepted_for_type():
    with pytest.raises(documents.IntakeRejected, match="not accepted"):
        documents.inspect(make_image("x"), "a.jpg", "image/jpeg", ["pdf"])


def test_corrupt_and_encrypted_route_to_manual_review():
    assert documents.inspect(b"%PDF-1.4\ngarbage", "c.pdf", None, ALL).status == "manual_review"
    w = PdfWriter()
    w.add_blank_page(100, 100)
    w.encrypt("secret", algorithm="RC4-128")
    buf = io.BytesIO()
    w.write(buf)
    r = documents.inspect(buf.getvalue(), "e.pdf", None, ALL)
    assert r.status == "manual_review" and "encrypted" in r.reason


def test_active_content_signal():
    data = make_pdf(["x"]).replace(b"/Type /Catalog", b"/Type /Catalog /OpenAction << /S /JavaScript /JS (x) >>")
    r = documents.inspect(data, "a.pdf", None, ALL)
    assert r.status == "manual_review" and any(s["code"] == "PDF_ACTIVE_CONTENT" for s in r.signals)


def test_display_name_strips_traversal():
    assert documents.safe_display_name("../../etc/passwd") == "passwd"
    assert "/" not in documents.safe_display_name("..\\..\\x.pdf")


def test_store_stays_in_upload_dir():
    with pytest.raises(documents.IntakeRejected):
        documents.store(b"x", "../escape.bin")


def test_extraction_confidence_and_evidence():
    tr = ocr.extract_text(make_pdf(["Institution Name: Alpha", "Cert No: C-1"]), "pdf")
    c = {x.field: x for x in ocr.extract_fields(tr, {"institution_name": {"labels": ["Institution Name"]},
                                                     "certificate_no": {"labels": ["Certificate No"],
                                                                        "alt_labels": ["Cert No"]},
                                                     "valid_until": {"labels": ["Valid Until"]}})}
    assert c["institution_name"].value == "Alpha" and c["institution_name"].confidence >= 0.9
    assert c["institution_name"].page == 1 and c["institution_name"].bbox
    assert c["certificate_no"].confidence < settings.low_confidence
    assert c["valid_until"].value is None and c["valid_until"].confidence == 0


def test_no_provider_for_images_without_tesseract():
    class NoOcr(ocr.OcrProvider):
        def supports(self, kind):
            return False
    assert ocr.extract_text(make_image("x"), "jpg", [NoOcr()]) is None
