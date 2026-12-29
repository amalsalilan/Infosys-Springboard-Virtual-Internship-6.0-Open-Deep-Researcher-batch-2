"""Safe document intake: size/extension/magic/parse checks, hashing, storage outside the web root.

Document content is treated as untrusted. Nothing in a document is executed, and links/QR payloads
found inside documents are never fetched.
"""

from __future__ import annotations

import hashlib
import io
import uuid
import warnings
from dataclasses import dataclass, field

from PIL import Image
from pypdf import PdfReader

from .config import settings

EXT_TYPES = {".pdf": "pdf", ".png": "png", ".jpg": "jpg", ".jpeg": "jpg"}
MAGIC = {"pdf": [b"%PDF-"], "png": [b"\x89PNG\r\n\x1a\n"], "jpg": [b"\xff\xd8\xff"]}
DECLARED_OK = {"pdf": {"application/pdf"}, "png": {"image/png"}, "jpg": {"image/jpeg", "image/jpg"}}
ACTIVE_PDF_MARKERS = [b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/OpenAction", b"/RichMedia"]


class IntakeRejected(Exception):
    """Upload refused before storage (unsupported type, too large, mismatched content)."""


@dataclass
class IntakeResult:
    kind: str
    sha256: str
    size: int
    stored_name: str
    pages: int | None = None
    width: int | None = None
    height: int | None = None
    status: str = "accepted"          # accepted | manual_review
    reason: str | None = None
    signals: list[dict] = field(default_factory=list)


def safe_display_name(name: str) -> str:
    base = name.replace("\\", "/").split("/")[-1]
    cleaned = "".join(ch for ch in base if ch.isalnum() or ch in "._- ")[:120].strip()
    return cleaned or "upload"


def sniff(data: bytes, ext_kind: str) -> bool:
    return any(data.startswith(m) for m in MAGIC[ext_kind])


def inspect(data: bytes, filename: str, declared_type: str | None, accepted_formats: list[str]) -> IntakeResult:
    if len(data) == 0:
        raise IntakeRejected("Empty file")
    if len(data) > settings.max_upload_bytes:
        raise IntakeRejected(f"File exceeds {settings.max_upload_bytes} bytes")
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    kind = EXT_TYPES.get(ext)
    if not kind:
        raise IntakeRejected(f"Unsupported extension '{ext or '(none)'}'. Allowed: PDF, PNG, JPG")
    if kind not in accepted_formats:
        raise IntakeRejected(f"Format {kind} is not accepted for this document type ({', '.join(accepted_formats)})")
    if declared_type and declared_type.split(";")[0].strip().lower() not in DECLARED_OK[kind] | {
            "application/octet-stream"}:
        raise IntakeRejected(f"Declared content type '{declared_type}' does not match extension")
    if not sniff(data, kind):
        raise IntakeRejected("File content does not match its extension (magic bytes check failed)")

    res = IntakeResult(kind=kind, sha256=hashlib.sha256(data).hexdigest(), size=len(data),
                       stored_name=f"{uuid.uuid4().hex}.bin")
    if kind == "pdf":
        _inspect_pdf(data, res)
    else:
        _inspect_image(data, res)
    return res


def _inspect_pdf(data: bytes, res: IntakeResult) -> None:
    present = [m.decode() for m in ACTIVE_PDF_MARKERS if m in data]
    if present:
        res.signals.append({"code": "PDF_ACTIVE_CONTENT", "detail": f"PDF declares active content markers {present};"
                            " not executed. Indicator for review only."})
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            res.status, res.reason = "manual_review", "PDF is encrypted/password-protected; content not read"
            return
        res.pages = len(reader.pages)
    except Exception as exc:  # corrupt/unparseable
        res.status, res.reason = "manual_review", f"PDF could not be parsed ({type(exc).__name__})"
        return
    if res.pages == 0:
        res.status, res.reason = "manual_review", "PDF has no pages"
    elif res.pages > settings.max_pdf_pages:
        res.status, res.reason = "manual_review", f"PDF has {res.pages} pages (> {settings.max_pdf_pages}); not processed"
    if present:
        res.status = "manual_review"
        res.reason = res.reason or "Active content markers present"
    meta = reader.metadata if res.status == "accepted" else None
    if meta:
        producer = str(meta.get("/Producer", "") or "")
        if producer and "SIH-SYNTHETIC" not in producer and "editor" in producer.lower():
            res.signals.append({"code": "PDF_EDITOR_METADATA",
                                "detail": f"Producer metadata '{producer[:60]}' suggests post-issue editing software."
                                          " Indicator only; not proof of alteration."})


def _inspect_image(data: bytes, res: IntakeResult) -> None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            Image.MAX_IMAGE_PIXELS = settings.max_image_pixels
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
            with Image.open(io.BytesIO(data)) as im:
                res.width, res.height = im.size
                exif = im.getexif()
                if not exif or 36867 not in exif.get_ifd(0x8769) and 306 not in exif:
                    res.signals.append({"code": "IMG_NO_CAPTURE_TIME",
                                        "detail": "Image carries no capture timestamp metadata. Informational only."})
    except (Image.DecompressionBombWarning, Image.DecompressionBombError):
        res.status, res.reason = "manual_review", "Image dimensions exceed safety limit; not processed"
    except Exception as exc:
        res.status, res.reason = "manual_review", f"Image could not be decoded ({type(exc).__name__})"


def store(data: bytes, stored_name: str) -> None:
    target = (settings.upload_dir / stored_name).resolve()
    if target.parent != settings.upload_dir.resolve():
        raise IntakeRejected("Invalid storage path")
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def load(stored_name: str) -> bytes:
    target = (settings.upload_dir / stored_name).resolve()
    if target.parent != settings.upload_dir.resolve():
        raise ValueError("Invalid storage path")
    return target.read_bytes()
