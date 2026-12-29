"""Generate clearly-labelled SYNTHETIC PDFs and images for the demo (no real records)."""

from __future__ import annotations

import io

from PIL import Image, ImageDraw

BANNER = "SYNTHETIC DEMO DOCUMENT - NOT A REAL RECORD - SIH26261 PROTOTYPE"


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(lines: list[str], producer: str = "SIH-SYNTHETIC-GENERATOR") -> bytes:
    """Minimal single-page PDF with one text-layer line per entry."""
    body = [f"BT /F1 9 Tf 1 0 0 1 50 800 Tm ({_esc(BANNER)}) Tj ET"]
    y = 760
    for ln in lines:
        body.append(f"BT /F1 12 Tf 1 0 0 1 60 {y} Tm ({_esc(ln)}) Tj ET")
        y -= 24
    stream = "\n".join(body).encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >>"
        b" /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Producer (" + _esc(producer).encode("latin-1") + b") /Title (Synthetic demo document) >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + o + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info 6 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def make_image(text: str, size=(1024, 768), color=(170, 190, 210)) -> bytes:
    im = Image.new("RGB", size, color)
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, size[0] - 20, size[1] - 20], outline=(60, 60, 60), width=4)
    d.text((40, 40), "SYNTHETIC DEMO IMAGE - NOT A REAL SITE", fill=(0, 0, 0))
    d.text((40, 70), text, fill=(0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=80)
    return buf.getvalue()
