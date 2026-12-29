"""Runtime settings. Everything is local; no external service is contacted."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("SIHV_DATA_DIR", BASE_DIR / "data")))
    rules_dir: Path = BASE_DIR / "rules"
    mock_dir: Path = BASE_DIR / "mock_data"
    static_dir: Path = BASE_DIR / "static"
    max_upload_bytes: int = int(os.environ.get("SIHV_MAX_UPLOAD_BYTES", 10 * 1024 * 1024))
    max_pdf_pages: int = 50
    max_image_pixels: int = 40_000_000
    low_confidence: float = 0.75
    # Demo mode enables seeded demo identities and the mock issuer provider.
    demo_mode: bool = os.environ.get("SIHV_DEMO_MODE", "1") != "0"
    # Fixed evaluation date makes the demo reproducible; unset = today.
    evaluation_date: str | None = os.environ.get("SIHV_EVALUATION_DATE")

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "sihv.db"


settings = Settings()
