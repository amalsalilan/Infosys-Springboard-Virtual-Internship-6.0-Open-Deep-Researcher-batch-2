"""Issuing-authority verification adapters.

Only a deterministic MOCK provider backed by mock_data/issuer_registry.json (synthetic) is implemented.
No live AICTE or issuer integration exists; issuer portals are never scraped.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date

from .config import settings
from .normalize import norm_name

STATUSES = ("verified", "mismatch", "expired", "pending", "source_unavailable", "manual_review_required")


@dataclass
class VerificationResult:
    status: str
    authority: str
    reference_id: str | None
    detail: str
    provider: str
    synthetic: bool


class VerificationProvider:
    name = "base"
    synthetic = False

    def verify(self, authority: str, reference_id: str | None, holder_name: str | None,
               on: date) -> VerificationResult:
        raise NotImplementedError


class MockIssuerProvider(VerificationProvider):
    name = "mock-issuer-registry"
    synthetic = True

    def __init__(self, registry: dict | None = None) -> None:
        self.reg = registry or json.loads((settings.mock_dir / "issuer_registry.json").read_text(encoding="utf-8"))

    def _r(self, status, authority, ref, detail):
        return VerificationResult(status, authority, ref, "[SYNTHETIC] " + detail, self.name, True)

    def verify(self, authority, reference_id, holder_name, on):
        auth = self.reg["authorities"].get(authority)
        if not auth:
            return self._r("manual_review_required", authority, reference_id, "No adapter configured for this authority.")
        if not auth.get("available", False):
            return self._r("source_unavailable", authority, reference_id, f"{auth['label']} is unavailable (mock).")
        if not reference_id:
            return self._r("manual_review_required", authority, None, "No reference number was extracted to verify.")
        if reference_id in self.reg.get("pending", []):
            return self._r("pending", authority, reference_id, "Authority has not yet responded (mock pending).")
        rec = self.reg["records"].get(reference_id)
        if not rec or rec["authority"] != authority:
            return self._r("manual_review_required", authority, reference_id, "Reference not found in mock registry.")
        if holder_name and norm_name(rec["holder"]) != norm_name(holder_name):
            return self._r("mismatch", authority, reference_id,
                           f"Registry holder '{rec['holder']}' differs from document '{holder_name}'.")
        if rec.get("valid_until") and date.fromisoformat(rec["valid_until"]) < on:
            return self._r("expired", authority, reference_id, f"Registry shows validity ended {rec['valid_until']}.")
        return self._r("verified", authority, reference_id, f"Record found; holder and validity agree ({auth['label']}).")


def get_provider() -> VerificationProvider:
    if settings.demo_mode:
        return MockIssuerProvider()
    raise RuntimeError("No authorized live verification provider is configured.")
