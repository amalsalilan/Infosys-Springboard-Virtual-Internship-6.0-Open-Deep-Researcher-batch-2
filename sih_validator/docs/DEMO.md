# Demo script (about 4 minutes)

Setup (once): `uv sync`, then `SIHV_EVALUATION_DATE=2026-12-29 uv run python -m app.seed`, then start
`uvicorn app.main:app --port 8765` and open http://localhost:8765.

**0:00 — Framing (20 s).** Point at the yellow banner: everything is synthetic, findings are advisory, and AICTE
officials decide. Point out that the app has no approve/reject button.

**0:20 — Dashboard (30 s).** Five synthetic cases. Each row shows the ruleset version, open deficiencies, anomaly
indicators (counted separately) and verification status. Filter by "Has open deficiencies". Switch *Acting as* to
viewer and note that the UI becomes read-only; the server also returns 403.

**0:50 — CASE-SYN-001, complete item (30 s).** The findings tab shows every rule passing with evidence (file, page,
excerpt, confidence). The verification tab shows three mock results marked `verified · SYNTHETIC`. One anomaly
indicator remains: its land deed is byte-identical to CASE-SYN-004's. It is worded as an indicator, not an
accusation.

**1:20 — CASE-SYN-002, missing and expired (40 s).** R-DEMO-003 fails because the building plan is missing.
R-DEMO-004 fails because the Fire NOC ended 2024-06-30. As reviewer, click *Resolve…* on the expired NOC and the
server refuses (403: a high-severity fail needs admin). Click *Request evidence…*, enter a reason, and the case
status becomes `evidence requested`. Open the audit tab and show the event with actor, rule version and reason.

**2:00 — CASE-SYN-003, cross-document mismatch (40 s).** X-DEMO-001 cites both documents with their excerpts: the
land deed names "Synthetic Gamma Educational Trust". R-DEMO-001 shows the form's trust registration number
(TR-SYN-3030) next to the certificate's (TR-SYN-3003). *Escalate…* with a reason.

**2:40 — CASE-SYN-004, duplicate signal (20 s).** ANOM-DUP-HASH links to the file in CASE-SYN-001. The next step is
"confirm whether reuse is legitimate", not "fraud".

**3:00 — CASE-SYN-005, provider and OCR edge cases (50 s).** Verification shows `pending` (land and fire),
`source_unavailable` (the pollution board mock is down) and `manual_review_required` (the corrupt scan). Processing
shows SYS-INTAKE: the corrupt PDF was routed to manual review. The low-resolution lab photo asks for clearer photos
or an inspection. On the documents tab, the Fire NOC's institution name has confidence 0.60 ("Inst. Name" alternate
label). Click *Correct…*, enter a reason, and the original OCR value stays visible. Re-run checks.

**3:50 — Wrap-up (20 s).** The checklist tab shows the rule source disclaimer and v1.1.0. The report tab is
printable. The audit tab's *Check hash chain* confirms the chain is intact. Close with: implemented means
deterministic checks and evidence; mocked means the issuer registry; the human decides.
