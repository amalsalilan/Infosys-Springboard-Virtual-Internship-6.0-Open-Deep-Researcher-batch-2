"""Modular text extraction (OCR) providers and rule-driven candidate field extraction.

Providers:
* PdfTextLayerProvider – reads the embedded text layer of PDFs (implemented, local).
* TesseractProvider    – OCR for images/scanned pages if pytesseract + the tesseract binary exist (optional, local).
If no provider can read a document, it is routed to manual review; nothing passes silently.
"""

from __future__ import annotations

import io
import re
import shutil
from dataclasses import dataclass

from pypdf import PdfReader


@dataclass
class Segment:
    page: int
    text: str
    bbox: list[float] | None  # [x0, y0, x1, y1] in PDF points, approximate
    conf: float               # provider-level confidence for the text itself


@dataclass
class TextResult:
    provider: str
    segments: list[Segment]
    note: str | None = None


class OcrProvider:
    name = "base"

    def supports(self, kind: str) -> bool:
        raise NotImplementedError

    def extract(self, data: bytes, kind: str) -> TextResult:
        raise NotImplementedError


class PdfTextLayerProvider(OcrProvider):
    name = "pdf-text-layer"

    def supports(self, kind: str) -> bool:
        return kind == "pdf"

    def extract(self, data: bytes, kind: str) -> TextResult:
        reader = PdfReader(io.BytesIO(data), strict=False)
        segs: list[Segment] = []
        for pno, page in enumerate(reader.pages, start=1):
            buf: list[Segment] = []

            def visit(text, cm, tm, font_dict, font_size, _buf=buf, _p=pno):
                t = text.strip()
                if not t:
                    return
                x, y = tm[4], tm[5]
                fs = (font_size or 10) * (tm[0] or 1)
                _buf.append(Segment(_p, t, [round(x, 1), round(y, 1), round(x + 0.5 * fs * len(t), 1),
                                            round(y + fs, 1)], 1.0))

            page.extract_text(visitor_text=visit)
            segs.extend(buf)
        return TextResult(self.name, segs, None if segs else "PDF has no text layer (scanned?)")


class TesseractProvider(OcrProvider):
    name = "tesseract"

    def __init__(self) -> None:
        try:
            import pytesseract  # noqa: F401
            self.available = shutil.which("tesseract") is not None
        except ImportError:
            self.available = False

    def supports(self, kind: str) -> bool:
        return self.available and kind in ("png", "jpg")

    def extract(self, data: bytes, kind: str) -> TextResult:
        import pytesseract
        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            d = pytesseract.image_to_data(im, output_type=pytesseract.Output.DICT)
        lines: dict[tuple, list[int]] = {}
        for i, word in enumerate(d["text"]):
            if word.strip():
                lines.setdefault((d["block_num"][i], d["line_num"][i]), []).append(i)
        segs = []
        for idx in lines.values():
            text = " ".join(d["text"][i] for i in idx)
            confs = [float(d["conf"][i]) for i in idx if float(d["conf"][i]) >= 0]
            x0 = min(d["left"][i] for i in idx)
            y0 = min(d["top"][i] for i in idx)
            x1 = max(d["left"][i] + d["width"][i] for i in idx)
            y1 = max(d["top"][i] + d["height"][i] for i in idx)
            segs.append(Segment(1, text, [x0, y0, x1, y1], (sum(confs) / len(confs) / 100) if confs else 0.0))
        return TextResult(self.name, segs)


def default_providers() -> list[OcrProvider]:
    return [PdfTextLayerProvider(), TesseractProvider()]


def extract_text(data: bytes, kind: str, providers: list[OcrProvider] | None = None) -> TextResult | None:
    for p in providers or default_providers():
        if p.supports(kind):
            return p.extract(data, kind)
    return None


@dataclass
class Candidate:
    field: str
    value: str | None
    confidence: float
    page: int | None
    excerpt: str | None
    bbox: list[float] | None


def _match(label: str, text: str) -> str | None:
    m = re.match(rf"^\s*{re.escape(label)}\s*[:\-]\s*(.+?)\s*$", text, flags=re.IGNORECASE)
    return m.group(1)[:200] if m else None


def extract_fields(result: TextResult, field_specs: dict[str, dict]) -> list[Candidate]:
    """Extract only fields configured for the document type. Exact label => high confidence,
    alternate label => lower confidence; provider confidence is multiplied in."""
    out = []
    for fname, spec in field_specs.items():
        found: Candidate | None = None
        for weight, labels in ((0.95, spec.get("labels", [])), (0.6, spec.get("alt_labels", []))):
            for seg in result.segments:
                for lab in labels:
                    v = _match(lab, seg.text)
                    if v:
                        found = Candidate(fname, v, round(weight * seg.conf, 3), seg.page, seg.text[:160], seg.bbox)
                        break
                if found:
                    break
            if found:
                break
        out.append(found or Candidate(fname, None, 0.0, None, None, None))
    return out
