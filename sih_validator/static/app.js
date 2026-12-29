// Reviewer UI. All data is rendered via textContent (never innerHTML) because document-derived
// text is untrusted.
"use strict";

const $ = (s) => document.querySelector(s);
let META = null;
let token = localStorage.getItem("sihv-token") || "demo-reviewer-token";

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

function toast(msg, isErr) {
  const t = $("#toast");
  t.textContent = msg;
  t.style.background = isErr ? "#b3261e" : "#1d2430";
  t.style.display = "block";
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.style.display = "none"), 4000);
}

async function api(path, opts = {}) {
  const headers = { "X-Demo-Token": token, ...(opts.headers || {}) };
  if (opts.json) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.json);
  }
  const r = await fetch(path, { ...opts, headers });
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail; } catch (_) { /* not json */ }
    throw new Error(`${r.status}: ${typeof detail === "string" ? detail : JSON.stringify(detail)}`);
  }
  return r.headers.get("content-type")?.includes("json") ? r.json() : r;
}

const pill = (outcome) => h("span", { class: `pill o-${outcome}` }, outcome.replace("_", " "));
const fmt = (ts) => (ts ? ts.replace("T", " ").replace("+00:00", " UTC") : "—");
const role = () => META.demo_users.find((u) => u.token === token)?.role || "viewer";

function render(...nodes) {
  const v = $("#view");
  v.replaceChildren(...nodes);
}

function askReason(title, fields) {
  // Modal dialog that returns {reason, ...extra} or null.
  return new Promise((resolve) => {
    const ta = h("textarea", { required: true, placeholder: "Reason (required, recorded in audit trail)" });
    const extra = (fields || []).map((f) => ({ ...f, el: f.el() }));
    const dlg = h("dialog", {},
      h("h3", {}, title),
      ...extra.map((f) => h("label", { class: "small" }, f.label, h("br"), f.el)),
      ta,
      h("div", { class: "actions" },
        h("button", { onclick: () => { dlg.close(); resolve(null); }, class: "ghost" }, "Cancel"),
        h("button", { onclick: () => {
          if (ta.value.trim().length < 5) { ta.focus(); return; }
          const out = { reason: ta.value.trim() };
          extra.forEach((f) => (out[f.key] = f.el.value));
          dlg.close(); resolve(out);
        } }, "Confirm")));
    document.body.append(dlg);
    dlg.addEventListener("close", () => dlg.remove());
    dlg.showModal();
  });
}

// ---------------- Dashboard ----------------
const filters = { q: "", status: "", deficient: "" };

async function dashboard() {
  render(h("div", { class: "state" }, "Loading cases…"));
  let cases;
  try { cases = await api("/api/cases"); } catch (e) {
    return render(h("div", { class: "card state err" }, `Could not load cases. ${e.message}`));
  }
  const statuses = [...new Set(cases.map((c) => c.status))].sort();
  const tbody = h("tbody");
  const draw = () => {
    const rows = cases.filter((c) =>
      (!filters.q || `${c.id} ${c.institution_label}`.toLowerCase().includes(filters.q.toLowerCase())) &&
      (!filters.status || c.status === filters.status) &&
      (!filters.deficient || (filters.deficient === "yes" ? c.open_deficiencies > 0 : c.open_deficiencies === 0)));
    tbody.replaceChildren(...(rows.length ? rows.map((c) => h("tr", { class: "click", onclick: () => (location.hash = `#/case/${c.id}`) },
      h("td", {}, h("strong", {}, c.id), h("br"), h("span", { class: "syn" }, "synthetic")),
      h("td", {}, META.categories[c.category] || c.category, h("div", { class: "muted small" }, `${c.ruleset_id} v${c.ruleset_version}`)),
      h("td", {}, c.institution_label),
      h("td", {}, c.submitted_at || "—"),
      h("td", {}, c.status.replaceAll("_", " ")),
      h("td", {}, c.reviewer || "unassigned"),
      h("td", { class: c.open_deficiencies ? "s-high" : "" }, String(c.open_deficiencies)),
      h("td", {}, c.anomaly_indicators ? h("span", { class: "pill o-indicator" }, `${c.anomaly_indicators} indicator(s)`) : "0"),
      h("td", { class: "small" }, Object.keys(c.verification).length
        ? Object.entries(c.verification).map(([k, n]) => h("div", {}, `${k.replaceAll("_", " ")}: ${n}`)) : h("span", { class: "muted" }, "not run")),
      h("td", { class: "small muted" }, c.last_activity ? `${c.last_activity.action.replaceAll("_", " ")} · ${c.last_activity.actor}` : "—"),
    )) : [h("tr", {}, h("td", { colspan: 10, class: "state" }, cases.length ? "No cases match these filters." : "No cases yet. Create one or reset the demo."))]));
  };
  const create = role() === "viewer" ? null : newCaseForm();
  render(
    h("div", { class: "card" },
      h("h2", {}, "Cases"),
      h("div", { class: "filters" },
        h("input", { placeholder: "Search ID or institution", value: filters.q, oninput: (e) => { filters.q = e.target.value; draw(); } }),
        h("select", { onchange: (e) => { filters.status = e.target.value; draw(); } },
          h("option", { value: "" }, "All statuses"), ...statuses.map((s) => h("option", { value: s, selected: s === filters.status }, s.replaceAll("_", " ")))),
        h("select", { onchange: (e) => { filters.deficient = e.target.value; draw(); } },
          h("option", { value: "" }, "Any deficiencies"), h("option", { value: "yes" }, "Has open deficiencies"), h("option", { value: "no" }, "No open deficiencies")),
        role() === "admin" ? h("button", { class: "ghost", onclick: resetDemo }, "Reset demo data") : null),
      h("table", {}, h("thead", {}, h("tr", {}, ...["Case", "Category / ruleset", "Institution", "Submitted", "Status", "Reviewer", "Open deficiencies", "Anomaly indicators", "Verification", "Recent activity"].map((t) => h("th", {}, t)))), tbody)),
    create,
    h("div", { class: "card small muted" },
      h("strong", {}, "Implemented vs mocked. "),
      `Implemented: ${META.implemented.join(", ")}. Mocked: ${META.mocked.join(", ")}.`));
  draw();
}

function newCaseForm() {
  const cat = h("select", {}, ...Object.entries(META.categories).map(([k, v]) => h("option", { value: k }, v)));
  const ver = h("select", {}, h("option", { value: "" }, "Latest effective"), ...META.rulesets.map((r) => h("option", { value: r.version }, `v${r.version} (from ${r.effective_from})`)));
  const name = h("input", { placeholder: "Synthetic institution name", required: true });
  const reg = h("input", { placeholder: "TR-SYN-0000" });
  return h("div", { class: "card" }, h("h2", {}, "Create synthetic case"),
    h("form", { class: "inline", onsubmit: async (e) => {
      e.preventDefault();
      try {
        const r = await api("/api/cases", { method: "POST", json: { category: cat.value, ruleset_version: ver.value || null,
          institution_label: name.value, form: { institution_name: name.value, trust_reg_no: reg.value } } });
        location.hash = `#/case/${r.id}`;
      } catch (err) { toast(err.message, true); }
    } },
    h("label", {}, "Category", cat), h("label", {}, "Ruleset", ver), h("label", {}, "Institution (synthetic)", name),
    h("label", {}, "Trust reg. no (form)", reg), h("button", { type: "submit" }, "Create")),
    h("p", { class: "small muted" }, "Labels are automatically marked [SYNTHETIC]. Do not enter real personal or institutional data."));
}

async function resetDemo() {
  if (!confirm("Wipe all local demo data and reseed the 5 synthetic cases?")) return;
  try { await api("/api/admin/reset-demo", { method: "POST" }); toast("Demo data reset"); dashboard(); } catch (e) { toast(e.message, true); }
}

// ---------------- Case detail ----------------
let tab = "findings";

async function caseView(id) {
  render(h("div", { class: "state" }, "Loading case…"));
  let d;
  try { d = await api(`/api/cases/${encodeURIComponent(id)}`); } catch (e) {
    return render(h("div", { class: "card state err" }, `Could not load case: ${e.message}`), h("a", { href: "#/" }, "← back"));
  }
  const c = d.case;
  const act = (label, fn, opts = {}) => h("button", { class: opts.ghost ? "ghost" : "", disabled: role() === "viewer", onclick: async () => {
    try { await fn(); caseView(id); } catch (e) { toast(e.message, true); }
  } }, label);
  const open = d.findings.filter((f) => f.review_status === "open").length;
  const tabs = ["findings", "documents", "checklist", "verification", "audit", "report"];
  const body = { findings: findingsTab, documents: documentsTab, checklist: checklistTab, verification: verificationTab, audit: auditTab, report: reportTab }[tab](d, id);
  render(
    h("p", {}, h("a", { href: "#/" }, "← All cases")),
    h("div", { class: "card" },
      h("h2", {}, `${c.id} · ${c.institution_label} `, h("span", { class: "syn" }, "synthetic")),
      h("div", { class: "grid" },
        h("div", { class: "kv" },
          h("div", {}, "Category"), h("div", {}, META.categories[c.category] || c.category),
          h("div", {}, "Ruleset"), h("div", {}, `${d.ruleset.id} v${d.ruleset.version}`),
          h("div", {}, "Status"), h("div", {}, h("strong", {}, c.status.replaceAll("_", " "))),
          h("div", {}, "Reviewer"), h("div", {}, c.reviewer || "unassigned"),
          h("div", {}, "Submitted"), h("div", {}, c.submitted_at || "—")),
        h("div", { class: "kv" }, ...Object.entries(c.form).flatMap(([k, v]) => [h("div", {}, k.replaceAll("_", " ")), h("div", {}, v)])),
        h("div", {},
          h("div", { class: "actions" },
            act("Run checks", () => api(`/api/cases/${id}/run-checks`, { method: "POST" })),
            act("Run mock issuer verification", () => api(`/api/cases/${id}/verify`, { method: "POST" }), { ghost: true })),
          h("p", { class: "small muted" }, `${open} finding(s) awaiting review. Verification uses a SYNTHETIC mock registry; no real authority is contacted.`),
          role() === "viewer" ? h("p", { class: "small err" }, "Viewer role: read-only (enforced by the server).") : recordReviewForm(id)))),
    h("div", { class: "tabs" }, ...tabs.map((t) => h("button", { class: t === tab ? "on" : "", onclick: () => { tab = t; caseView(id); } }, t))),
    body);
}

function recordReviewForm(id) {
  const sel = h("select", {},
    h("option", { value: "preliminary_review_complete" }, "Preliminary review complete (forward to officials)"),
    h("option", { value: "request_additional_evidence" }, "Request additional evidence"),
    h("option", { value: "escalate_for_manual_review" }, "Escalate for manual review"),
    h("option", { value: "recommend_inspection" }, "Recommend physical inspection"));
  return h("div", { class: "actions" }, sel, h("button", { onclick: async () => {
    const r = await askReason(`Record review: ${sel.selectedOptions[0].text}`);
    if (!r) return;
    try { await api(`/api/cases/${id}/review`, { method: "POST", json: { outcome: sel.value, note: r.reason } }); toast("Review recorded"); caseView(id); }
    catch (e) { toast(e.message, true); }
  } }, "Record review"),
  h("div", { class: "small muted" }, "There is intentionally no approve/reject: statutory decisions are made by AICTE officials."));
}

function evidence(ev) {
  return h("div", { class: "ev" }, ...ev.map((e) => h("div", {},
    e.document_id ? h("a", { href: "#", onclick: (x) => { x.preventDefault(); openDoc(e.document_id); } }, `${e.file || e.document_id}`) : null,
    e.case_id ? ` (in ${e.case_id})` : "",
    e.source ? `Application form → ${e.field}: ` : "",
    e.source ? h("code", {}, e.value ?? "—") : "",
    e.field && !e.source ? [" · ", e.field, ": ", h("code", {}, e.value ?? "—")] : "",
    e.page ? ` · page ${e.page}` : "",
    e.confidence !== undefined && e.confidence !== null ? ` · conf ${Number(e.confidence).toFixed(2)}` : "",
    e.bbox ? h("span", { class: "muted" }, ` · bbox≈[${e.bbox.join(", ")}]`) : "",
    e.excerpt ? h("div", { class: "muted" }, "Excerpt: “", e.excerpt, "”") : "",
    e.verification_id ? `Verification ${e.verification_id} · ${e.provider} · ref ${e.reference_id ?? "—"} · requested ${fmt(e.requested_at)} · responded ${fmt(e.responded_at)}${e.synthetic ? " · SYNTHETIC" : ""}` : "",
    e.sha256 && !e.field ? h("span", { class: "muted" }, ` · sha256 ${e.sha256}…`) : "")));
}

async function openDoc(docId) {
  try {
    const r = await api(`/api/documents/${docId}/file`);
    const url = URL.createObjectURL(await r.blob());
    window.open(url, "_blank", "noopener");
  } catch (e) { toast(e.message, true); }
}

function findingsTab(d, id) {
  const groups = [["compliance", "Regulatory checklist findings (deterministic rules)"], ["processing", "Document processing (routed to manual review)"],
    ["verification", "Issuing-authority verification (mock, synthetic)"], ["anomaly", "Anomaly indicators — for investigation only, not proof of forgery or misconduct"]];
  if (!d.findings.length) return h("div", { class: "card state" }, "No findings yet. Upload documents and click “Run checks”.");
  return h("div", {}, ...groups.map(([k, title]) => {
    const fs = d.findings.filter((f) => f.kind === k).sort((a, b) => (a.outcome === "pass") - (b.outcome === "pass"));
    return h("div", { class: "card" }, h("h3", {}, title, h("span", { class: "muted small" }, ` (${fs.length})`)),
      fs.length ? fs.map((f) => h("div", { class: `finding ${f.outcome}` },
        h("div", {}, pill(f.outcome), " ", h("span", { class: `s-${f.severity} small` }, `severity: ${f.severity}`), " · ",
          h("strong", {}, f.rule_id), h("span", { class: "muted small" }, ` v${f.rule_version} (ruleset v${f.ruleset_version}) · ${f.id}`)),
        h("div", {}, f.reason),
        h("div", { class: "small muted" }, `Affects: ${f.target || "case"} · Review status: ${f.review_status}`, f.reviewed_by ? ` by ${f.reviewed_by} — “${f.review_reason}”` : ""),
        f.evidence.length ? evidence(f.evidence) : h("div", { class: "ev muted" }, "No evidence available (document absent)."),
        h("div", { class: "small" }, h("strong", {}, "Next step: "), f.next_step),
        f.outcome !== "pass" && role() !== "viewer" ? h("div", { class: "actions" },
          ...[["resolve", "Resolve…"], ["request_evidence", "Request evidence…"], ["escalate", "Escalate…"], ["acknowledge", "Acknowledge…"]].map(([a, l]) =>
            h("button", { class: "sm ghost", onclick: async () => {
              const r = await askReason(`${l.replace("…", "")} ${f.id}`);
              if (!r) return;
              try { await api(`/api/findings/${f.id}/action`, { method: "POST", json: { action: a, reason: r.reason } }); toast("Recorded"); caseView(id); }
              catch (e) { toast(e.message, true); }
            } }, l))) : null))
        : h("div", { class: "muted small" }, "None."));
  }));
}

function documentsTab(d, id) {
  const type = h("select", {}, ...Object.entries(d.ruleset.document_types).map(([k, v]) => h("option", { value: k }, `${v.label} [${v.accepted_formats.join("/")}]`)));
  const file = h("input", { type: "file", accept: ".pdf,.png,.jpg,.jpeg" });
  const upload = role() === "viewer" ? null : h("form", { class: "inline", onsubmit: async (e) => {
    e.preventDefault();
    if (!file.files[0]) return toast("Choose a file", true);
    const fd = new FormData(); fd.append("doc_type", type.value); fd.append("file", file.files[0]);
    try {
      const r = await api(`/api/cases/${id}/documents`, { method: "POST", body: fd });
      toast(`Uploaded: ${r.status.processing_status}${r.status.processing_reason ? " – " + r.status.processing_reason : ""}`);
      caseView(id);
    } catch (err) { toast(err.message, true); }
  } }, h("label", {}, "Document type", type), h("label", {}, "File (PDF/PNG/JPG, max 10 MB)", file), h("button", { type: "submit" }, "Upload"));
  return h("div", {},
    h("div", { class: "card" }, h("h3", {}, "Upload synthetic document"), upload || h("p", { class: "muted" }, "Read-only role."),
      h("p", { class: "small muted" }, "Files are checked (extension, declared type, magic bytes, size, parseability), hashed with SHA-256 and stored outside the web root. Unreadable, encrypted or low-confidence documents are routed to manual review.")),
    ...(d.documents.length ? d.documents.map((doc) => h("div", { class: "card" },
      h("div", {}, h("strong", {}, doc.original_name), " ", h("span", { class: "syn" }, doc.doc_type), " ",
        pill(doc.processing_status === "accepted" ? "pass" : "needs_review"),
        h("span", { class: "muted small" }, ` ${doc.id} · ${doc.media_type} · ${doc.size} bytes · ${doc.pages ? doc.pages + " page(s)" : doc.width ? doc.width + "×" + doc.height : ""} · sha256 ${doc.sha256.slice(0, 16)}… · by ${doc.uploaded_by}`),
        " ", h("button", { class: "sm ghost", onclick: () => openDoc(doc.id) }, "Open")),
      doc.processing_reason ? h("div", { class: "err small" }, doc.processing_reason) : null,
      doc.signals.length ? h("div", { class: "small" }, ...doc.signals.map((s) => h("div", {}, h("span", { class: "pill o-indicator" }, s.code), " ", s.detail))) : null,
      doc.fields.length ? h("table", {}, h("thead", {}, h("tr", {}, ...["Field", "OCR value (original)", "Current value", "Confidence", "Page / excerpt", "Provider", ""].map((t) => h("th", {}, t)))),
        h("tbody", {}, ...doc.fields.map((f) => h("tr", {},
          h("td", {}, f.field), h("td", {}, h("code", {}, f.ocr_value ?? "— not found —")),
          h("td", {}, f.value ?? "—", f.corrected_by ? h("div", { class: "corrected" }, `corrected by ${f.corrected_by}: “${f.correction_reason}”`) : ""),
          h("td", { class: f.confidence < 0.75 ? "s-medium" : "" }, f.confidence?.toFixed(2)),
          h("td", { class: "small" }, f.page ? `p.${f.page} ` : "", f.excerpt ? h("span", { class: "muted" }, `“${f.excerpt}”`) : ""),
          h("td", { class: "small muted" }, f.provider),
          h("td", {}, role() === "viewer" ? "" : h("button", { class: "sm ghost", onclick: async () => {
            const r = await askReason(`Correct ${f.field}`, [{ key: "value", label: "Corrected value", el: () => h("input", { value: f.value ?? "" }) }]);
            if (!r) return;
            try { await api(`/api/fields/${f.id}/correct`, { method: "POST", json: { value: r.value, reason: r.reason } }); toast("Correction saved (original OCR value kept). Re-run checks."); caseView(id); }
            catch (e) { toast(e.message, true); }
          } }, "Correct…")))))) : h("p", { class: "small muted" }, doc.doc_type === "INFRA_PHOTO" ? "Photographs are not text-extracted; only observable quality indicators are checked." : "No extracted fields.")))
      : [h("div", { class: "card state" }, "No documents uploaded yet.")]));
}

function checklistTab(d) {
  return h("div", { class: "card" }, h("h3", {}, `${d.ruleset.id} v${d.ruleset.version} (effective ${d.ruleset.effective_from})`),
    h("p", { class: "err small" }, d.ruleset.source),
    h("table", {}, h("thead", {}, h("tr", {}, ...["Rule", "Description", "Required", "Accepted document types", "Checks", "Version"].map((t) => h("th", {}, t)))),
      h("tbody", {}, ...d.ruleset.rules.map((r) => h("tr", {}, h("td", {}, h("strong", {}, r.id)), h("td", {}, r.description), h("td", {}, r.required ? "required" : "optional"),
        h("td", {}, r.accepted_doc_types.join(", ") || "(all documents)"), h("td", { class: "small" }, r.checks.map((c) => h("div", {}, c.type, c.field ? ` · ${c.field}` : "", c.form_field ? ` ↔ form.${c.form_field}` : "", c.hint ? ` (${c.hint})` : ""))), h("td", {}, r.version))))));
}

function verificationTab(d) {
  return h("div", { class: "card" }, h("h3", {}, "Verification requests (mock issuer registry — SYNTHETIC outcomes)"),
    d.verifications.length ? h("table", {}, h("thead", {}, h("tr", {}, ...["ID", "Document", "Authority", "Reference", "Status", "Detail", "Requested", "Responded", "Provider"].map((t) => h("th", {}, t)))),
      h("tbody", {}, ...d.verifications.slice().reverse().map((v) => h("tr", {}, h("td", {}, v.id), h("td", {}, v.document_id), h("td", {}, v.authority), h("td", {}, v.reference_id ?? "—"),
        h("td", {}, pill(v.status === "verified" ? "pass" : ["mismatch", "expired"].includes(v.status) ? "fail" : "needs_review"), " ", v.status.replaceAll("_", " ")),
        h("td", { class: "small" }, v.detail), h("td", { class: "small" }, fmt(v.requested_at)), h("td", { class: "small" }, fmt(v.responded_at)), h("td", { class: "small muted" }, v.provider)))))
      : h("p", { class: "muted" }, "No verification run yet."));
}

function auditTab(d) {
  const verify = h("button", { class: "sm ghost", onclick: async () => {
    try { const r = await api("/api/audit/verify"); toast(r.ok ? `Hash chain intact over ${r.events} events` : `Chain broken at event ${r.broken_at_seq}`, !r.ok); } catch (e) { toast(e.message, true); }
  } }, "Check hash chain");
  return h("div", { class: "card" }, h("h3", {}, "Audit timeline (append-only table with hash chain; tamper-evident for row edits, not tamper-proof) "), verify,
    h("ul", { class: "timeline" }, ...d.audit.slice().reverse().map((a) => h("li", {},
      h("strong", {}, a.action.replaceAll("_", " ")), ` · ${a.actor} (${a.role}) · ${fmt(a.ts)}`, a.ruleset ? ` · rules ${a.ruleset}` : "", a.finding_id ? ` · finding ${a.finding_id}` : "",
      h("div", { class: "muted" }, Object.entries(a.details).map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · "))))));
}

function reportTab(d) {
  const c = d.case;
  return h("div", { class: "card" },
    h("h2", {}, `Preliminary validation report — ${c.id}`),
    h("p", { class: "err small" }, "SYNTHETIC DEMO. Advisory, evidence-linked output for authorized reviewers; not a regulatory decision."),
    h("div", { class: "kv" }, h("div", {}, "Institution"), h("div", {}, c.institution_label), h("div", {}, "Ruleset"), h("div", {}, `${d.ruleset.id} v${d.ruleset.version}`),
      h("div", {}, "Rule source"), h("div", {}, d.ruleset.source), h("div", {}, "Evaluation date"), h("div", {}, META.evaluation_date),
      h("div", {}, "Status"), h("div", {}, c.status)),
    h("h3", {}, "Summary (generated from stored findings by a deterministic template; no LLM)"),
    h("ul", {}, ...d.summary.text.map((t) => h("li", {}, t))),
    h("h3", {}, "Findings"),
    h("table", {}, h("thead", {}, h("tr", {}, ...["ID", "Kind", "Rule", "Outcome", "Severity", "Reason", "Review"].map((t) => h("th", {}, t)))),
      h("tbody", {}, ...d.findings.map((f) => h("tr", {}, h("td", { class: "small" }, f.id), h("td", {}, f.kind), h("td", {}, `${f.rule_id} v${f.rule_version}`), h("td", {}, f.outcome), h("td", {}, f.severity), h("td", { class: "small" }, f.reason), h("td", { class: "small" }, f.review_status))))),
    h("p", {}, h("button", { class: "ghost", onclick: () => window.print() }, "Print / save as PDF")));
}

// ---------------- Router ----------------
async function route() {
  const m = location.hash.match(/^#\/case\/(.+)$/);
  if (m) caseView(decodeURIComponent(m[1])); else dashboard();
}

async function boot() {
  try { META = await (await fetch("/api/meta")).json(); } catch (e) {
    return render(h("div", { class: "card state err" }, "API unreachable. Is the server running?"));
  }
  $("#evaldate").textContent = `Evaluation date: ${META.evaluation_date}`;
  const sel = $("#user");
  META.demo_users.forEach((u) => sel.append(h("option", { value: u.token, selected: u.token === token }, `${u.name} (${u.role})`)));
  sel.addEventListener("change", () => { token = sel.value; localStorage.setItem("sihv-token", token); route(); });
  window.addEventListener("hashchange", route);
  route();
}
boot();
