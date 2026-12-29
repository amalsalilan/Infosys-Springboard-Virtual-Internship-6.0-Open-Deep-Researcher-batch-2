# SIH26261 — Application Validation & Review Workbench (prototype)

**Problem statement:** SIH26261 — *AI-Powered Application Validation, Document Authentication and Regulatory
Compliance Verification* · AICTE · Regulation Bureau · Smart Automation · Software.

> **Decision-support boundary.** This workbench helps *authorized reviewers* with preliminary checks. It surfaces
> evidence-linked findings and organises human review. It **does not** approve, reject or make any statutory
> decision; there is deliberately no approve/reject action. Regulatory scrutiny, inspection and final decisions
> rest with authorized AICTE officials.
>
> **All data is synthetic.** Every institution, record, document and issuing-authority response in this repository
> is invented and labelled `SYNTHETIC`/`DEMO`. The ruleset is **illustrative only** and is *not* a statement of
> current AICTE requirements.

This lives as a self-contained subproject in the `odr` repository. The existing LangGraph deep-research agent
(`../src`, `../notebooks`) is untouched and unrelated; this app does not use any LLM or external API.

## Quick start

Requirements: Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/).

```bash
cd sih_validator
uv sync                                         # installs fastapi, uvicorn, pypdf, pillow (+ dev: pytest, ruff)
SIHV_EVALUATION_DATE=2026-12-29 uv run python -m app.seed   # wipe data/ and seed 5 synthetic cases
SIHV_EVALUATION_DATE=2026-12-29 uv run uvicorn app.main:app --port 8765
# open http://localhost:8765
```

PowerShell: `$env:SIHV_EVALUATION_DATE="2026-12-29"` before the same commands. The fixed evaluation date keeps
expiry results reproducible; leave it unset to evaluate against today.

**Demo identities** (demo mode only, chosen from the "Acting as" dropdown; sent as `X-Demo-Token`):

| Token | User | Role | Can |
|---|---|---|---|
| `demo-viewer-token` | viewer.demo | viewer | read only |
| `demo-reviewer-token` | reviewer.demo | reviewer | create cases, upload, run checks/verification, correct fields, review actions |
| `demo-reviewer2-token` | reviewer2.demo | reviewer | same |
| `demo-admin-token` | admin.demo | admin | all of the above + resolve high-severity failures, assign, delete case, reset demo |

These are *not* an authentication scheme: they are fixed demo tokens. Permissions are enforced on the server
(`app/auth.py`, `require()` in every service function), not only hidden in the UI. Setting `SIHV_DEMO_MODE=0`
disables the demo identities and the mock verifier; there is no real identity provider yet.

## Architecture

```
static/            Vanilla-JS reviewer UI (renders all data via textContent; strict CSP)
app/main.py        FastAPI routes, security headers
app/service.py     Case workflow: create → upload → extract → checks → verify → review; audit on every write
app/rules.py       Versioned ruleset loader + selection by category/effective date
rules/*.json       Illustrative demo rulesets v1.0.0 and v1.1.0 (document types, field labels, checks)
app/documents.py   Upload safety: size, extension, declared type, magic bytes, parse, encryption, active content
app/ocr.py         Pluggable text providers (PDF text layer; optional Tesseract) + rule-driven field extraction
app/validation.py  Deterministic checks (compliance findings) and anomaly indicators, kept separate
app/verification.py Issuer verification adapter interface + deterministic MOCK provider
app/audit.py       Append-only audit table with SHA-256 hash chain
app/db.py          SQLite schema (data/sihv.db)
app/seed.py        Demo reset + 5 synthetic cases; app/synthetic.py generates the labelled PDFs/images
scripts/evaluate.py Metrics on labelled synthetic cases
```

**Implemented (real code paths):** upload validation and hashing, PDF text-layer extraction with page, excerpt
and approximate bounding box, configurable deterministic checks, duplicate hash/reference detection, reviewer
workflow with server-side roles, field correction preserving the original OCR value, audit hash chain, and a
template-based summary grounded only in stored findings.

**Mocked / not implemented:** issuing-authority verification (`MockIssuerProvider` reads
`mock_data/issuer_registry.json`, and every result is prefixed `[SYNTHETIC]`); demo identities. There is **no
live AICTE or issuer integration**, and no portal is ever scraped. A live adapter would implement
`VerificationProvider.verify()` only once official documentation, authorization and credentials exist. No LLM is
used, and the summary generator never changes a result.

**Image OCR:** `TesseractProvider` activates only if `pytesseract` (`uv sync --extra ocr`) and the `tesseract`
binary are installed. Without them, image documents that need text extraction are routed to **manual review**,
and infrastructure photos only get observable quality indicators (resolution, capture-time metadata). No
computer-vision model judges infrastructure compliance.

## Case lifecycle

1. Create a case (category → ruleset version pinned at creation; label auto-tagged `[SYNTHETIC]`).
2. Upload documents per document type. The upload is rejected (HTTP 415, audited) for an unsupported extension,
   a type mismatch, failed magic bytes, an empty file or more than 10 MB. These go to **manual review** rather than
   passing: corrupt, encrypted or >50-page PDFs; PDFs with active-content markers (`/JavaScript`, `/Launch`, …);
   undecodable or oversized images; and documents with no text layer or no OCR provider.
3. Fields configured for that document type are extracted, each with a confidence and evidence (page, excerpt,
   approximate bbox). An exact label gives 0.95 confidence and an alternate label 0.60. Values under 0.75 are never
   auto-checked; they produce a *needs review* finding until a reviewer corrects or confirms them.
4. **Run checks:** `document_present`, `field_required`, `format`, `not_expired`, `match_form`, `match_across`,
   `image_quality`. Every finding records its kind, outcome, severity, rule ID and version, ruleset version, a
   plain-language reason, the target, evidence, the next step and its review status.
5. **Anomaly indicators** (separate kind, outcome `indicator`) include duplicate SHA-256 across or within cases,
   a reference number reused in a different file, active-content markers, editor metadata, and a missing capture
   time. Each is worded as a prompt for investigation, never proof. There is no single risk score.
6. **Mock verification** produces `verified`, `mismatch`, `expired`, `pending`, `source_unavailable` or
   `manual_review_required`, with provider, authority, reference, and request and response timestamps.
7. **Reviewer actions:** resolve, request evidence, escalate or acknowledge, each with a mandatory reason.
   Resolving a high-severity *fail* needs the admin role. A case-level review (preliminary review complete, request
   evidence, escalate, recommend inspection) can only be marked complete with no open findings.
8. **Audit timeline** per case records actor, role, timestamp, action, ruleset, finding and details.

## Rule configuration

The rulesets are `rules/demo_ruleset_<version>.json`. Each defines `ruleset_id`, `version`, `effective_from`,
`source` (with an explicit disclaimer), `document_types` (accepted formats, field labels and alternate labels,
verification mapping) and `categories → rules[]` (`id`, `description`, `required`, `accepted_doc_types`, `checks`,
`version`). A new case uses the newest version effective on the evaluation date unless one is chosen explicitly.
The report and checklist tabs show the rule source and version. **Real rules must be supplied or approved by
authorized AICTE personnel**; the demo rules (registration number format, an 800×600 photo threshold, and so on)
are invented for illustration.

## Privacy, security, retention

- Uploads are stored as random `*.bin` names under `data/uploads/`, outside `static/`. They are served only
  through an authenticated endpoint with `Content-Security-Policy: sandbox`. Display names are sanitised, and the
  storage path is checked to stay inside the upload directory.
- Document content is never executed, and links or QR payloads inside documents are never fetched. Extracted text
  is treated as untrusted data and rendered via `textContent`. The app logs no document contents (uvicorn access
  logs record paths only).
- No data leaves the machine. No optional external provider is wired in.
- **Retention:** everything lives in `data/` (gitignored). `python -m app.seed` or *Reset demo data* (admin)
  deletes the whole folder. `DELETE /api/cases/{id}` (admin) removes the case's files and rows but keeps its audit
  events, which never contain document content.
- **Audit integrity:** SQLite triggers refuse UPDATE and DELETE on `audit_events`, and each row carries a SHA-256
  hash chained to the previous one (*Check hash chain* in the audit tab). This makes casual edits *detectable*. It
  is **not tamper-proof**: someone with write access to the database file can drop the triggers and rebuild the
  chain.

## Tests and checks

```bash
uv run pytest -q          # 41 tests
uv run ruff check .
uv run python -m scripts.evaluate
```

The tests cover rule selection and versioning; expiry boundary, format, missing-document, mismatch,
low-confidence and unreadable cases; the photo threshold; duplicate hash detection across cases; OCR failure
routing; all six verification statuses; server-side role enforcement; upload rejection, size limits, path
traversal and encrypted, corrupt or active-content PDFs; field-correction provenance; audit event creation;
append-only triggers; and hash-chain tamper detection.

### Measured metrics (synthetic only)

`scripts/evaluate.py` on the 5 seed cases (23 synthetic documents, hand-labelled in `mock_data/labels.json`),
evaluation date 2026-12-29:

| Metric | Result |
|---|---|
| Field extraction exact match (19 labelled fields) | 19/19 |
| Flag precision at (case, rule) level | 15/15 |
| Flag recall at (case, rule) level | 15/15 |
| Average `run_checks` time per case | ~2–3 ms |
| Seed + process all cases | ~0.3 s |
| Unavailable provider behaviour | `source_unavailable`, routed to review |

These numbers say **nothing about real-world performance**. The synthetic PDFs come from the same label templates
the extractor looks for, so perfect scores are expected. Real scanned documents, varied layouts and OCR noise
would need a properly labelled, authorized dataset.

## Known limitations

- Extraction is label-based on PDF text layers. Scanned PDFs and images need Tesseract, which was not installed or
  tested here. Bounding boxes from the text layer are approximate.
- The ruleset, registry and labels are invented. There is no real AICTE rule content.
- Demo-token "auth", single SQLite file, no multi-user concurrency hardening, no malware/AV scanning.
- Infrastructure image checks are limited to resolution and metadata indicators.

## 3–5 minute demo walkthrough

See [docs/DEMO.md](docs/DEMO.md).
