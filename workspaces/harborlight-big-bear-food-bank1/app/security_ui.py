"""Operational HTML UI for PR QA-38 — Production Security and Privacy Governance."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

security_ui_router = APIRouter(tags=["security-ui"])

SECURITY_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Harborlight — Security &amp; Privacy Governance (PR QA-38)</title>
  <style>
    :root {
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-alt: #334155;
      --border: #475569;
      --text: #f8fafc;
      --muted: #94a3b8;
      --primary: #38bdf8;
      --success: #22c55e;
      --warning: #f59e0b;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: Inter, system-ui, -apple-system, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    header {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      padding: 1rem 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 1rem;
    }
    header h1 { margin: 0; font-size: 1.25rem; }
    header p { margin: 0.2rem 0 0; color: var(--muted); font-size: 0.85rem; }
    .controls { display: flex; gap: 0.75rem; align-items: center; }
    main { max-width: 1280px; margin: 1.5rem auto; padding: 0 1.5rem 2rem; display: grid; gap: 1.5rem; }
    .banner {
      padding: 0.85rem 1rem;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--surface);
      font-size: 0.9rem;
    }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 1.5rem; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 1.25rem;
    }
    .card h2 { margin: 0 0 1rem; font-size: 1rem; color: var(--primary); }
    label { display: block; font-size: 0.8rem; color: var(--muted); margin: 0.6rem 0 0.25rem; }
    input, select, textarea {
      width: 100%;
      padding: 0.55rem 0.75rem;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--text);
      font-size: 0.875rem;
    }
    button {
      margin-top: 0.85rem;
      padding: 0.55rem 1rem;
      border-radius: 6px;
      border: none;
      background: var(--primary);
      color: #0f172a;
      font-weight: 600;
      cursor: pointer;
      font-size: 0.875rem;
    }
    button.secondary { background: var(--surface-alt); color: var(--text); margin-top: 0; }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 0.6rem 0.5rem; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .badge {
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }
    .badge-ok { background: rgba(34, 197, 94, 0.2); color: var(--success); }
    .badge-warn { background: rgba(245, 158, 11, 0.2); color: var(--warning); }
    .badge-danger { background: rgba(239, 68, 68, 0.2); color: var(--danger); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Harborlight — Security &amp; Privacy Governance</h1>
      <p>PR QA-38 · Production Security Review, Privacy Controls, Redaction &amp; Audit Integrity</p>
    </div>
    <div class="controls">
      <label for="roleSelect" style="margin:0;">Role:</label>
      <select id="roleSelect" style="width:auto;">
        <option value="admin">admin</option>
        <option value="security_officer">security_officer</option>
        <option value="staff">staff</option>
        <option value="readonly">readonly</option>
      </select>
      <button class="secondary" onclick="refreshAll()">Refresh Data</button>
    </div>
  </header>

  <main>
    <div id="statusBanner" class="banner" role="status">Loading security readiness...</div>

    <div class="grid-2">
      <section class="card">
        <h2>Log Security / Privacy Finding</h2>
        <label for="findingDomain">Control Domain</label>
        <select id="findingDomain">
          <option value="authentication">authentication</option>
          <option value="authorization">authorization</option>
          <option value="database_access">database_access</option>
          <option value="encryption">encryption</option>
          <option value="secrets_management">secrets_management</option>
          <option value="session_security">session_security</option>
          <option value="audit_integrity">audit_integrity</option>
          <option value="data_retention">data_retention</option>
          <option value="ai_data_handling">ai_data_handling</option>
        </select>
        <label for="findingSeverity">Severity</label>
        <select id="findingSeverity">
          <option value="medium">medium</option>
          <option value="high">high</option>
          <option value="critical">critical</option>
          <option value="low">low</option>
        </select>
        <label for="findingTitle">Title</label>
        <input id="findingTitle" placeholder="e.g., Enforce strict CORS origins in production" />
        <label for="findingDesc">Description</label>
        <textarea id="findingDesc" rows="2" placeholder="Describe impact and affected component"></textarea>
        <button onclick="submitFinding()">Submit Finding</button>
      </section>

      <section class="card">
        <h2>Sensitive-Data Redaction Tester</h2>
        <label for="redactInput">Input Text (SSN, Email, Phone, API Token)</label>
        <textarea id="redactInput" rows="4" placeholder="Paste sample log or intake text to verify PII/secret redaction..."></textarea>
        <button onclick="runRedaction()">Redact Sensitive Data</button>
        <pre id="redactOutput" style="margin-top:0.75rem; white-space:pre-wrap; color:var(--muted); font-size:0.8rem;"></pre>
      </section>
    </div>

    <section class="card">
      <h2>Security &amp; Privacy Findings</h2>
      <table>
        <thead>
          <tr><th>ID</th><th>Domain</th><th>Severity</th><th>Status</th><th>Title</th></tr>
        </thead>
        <tbody id="findingsBody"></tbody>
      </table>
    </section>

    <section class="card">
      <h2>Data Retention Policies</h2>
      <table>
        <thead>
          <tr><th>Policy ID</th><th>Data Category</th><th>Retention (Days)</th><th>Method</th><th>PII</th></tr>
        </thead>
        <tbody id="retentionBody"></tbody>
      </table>
    </section>

    <section class="card">
      <h2>Tamper-Evident Security Audit Log</h2>
      <table>
        <thead>
          <tr><th>Entry ID</th><th>Actor</th><th>Role</th><th>Action</th><th>Hash Prefix</th></tr>
        </thead>
        <tbody id="auditBody"></tbody>
      </table>
    </section>
  </main>

  <script>
    function headers() {
      return {
        "Content-Type": "application/json",
        "X-Role": document.getElementById("roleSelect").value,
        "X-Actor": "ui-operator"
      };
    }

    async function refreshAll() {
      const [readinessRes, findingsRes, retentionRes, auditRes] = await Promise.all([
        fetch("/api/v1/security/readiness", { headers: headers() }),
        fetch("/api/v1/security/findings", { headers: headers() }),
        fetch("/api/v1/security/retention-policies", { headers: headers() }),
        fetch("/api/v1/security/audit", { headers: headers() })
      ]);
      if (readinessRes.ok) {
        const r = await readinessRes.json();
        const banner = document.getElementById("statusBanner");
        banner.textContent = r.release_ready
          ? `RELEASE READY · Audit chain valid (${r.audit_entry_count} entries) · ${r.domains_covered} security domains covered`
          : `RELEASE BLOCKED · ${r.blocking_reasons.join(" | ")}`;
      }
      if (findingsRes.ok) {
        const items = await findingsRes.json();
        document.getElementById("findingsBody").innerHTML = items.map(f =>
          `<tr><td>${f.finding_id}</td><td>${f.domain}</td><td><span class="badge ${f.severity === 'critical' || f.severity === 'high' ? 'badge-danger' : 'badge-warn'}">${f.severity}</span></td><td>${f.status}</td><td>${f.title}</td></tr>`
        ).join("") || "<tr><td colspan='5'>No findings logged.</td></tr>";
      }
      if (retentionRes.ok) {
        const items = await retentionRes.json();
        document.getElementById("retentionBody").innerHTML = items.map(p =>
          `<tr><td>${p.policy_id}</td><td>${p.data_category}</td><td>${p.retention_days}</td><td>${p.deletion_method}</td><td>${p.contains_pii ? 'Yes' : 'No'}</td></tr>`
        ).join("");
      }
      if (auditRes.ok) {
        const data = await auditRes.json();
        document.getElementById("auditBody").innerHTML = data.entries.slice(0, 15).map(e =>
          `<tr><td>${e.entry_id}</td><td>${e.actor}</td><td>${e.role}</td><td>${e.action}</td><td><code>${e.entry_hash.slice(0, 12)}</code></td></tr>`
        ).join("");
      }
    }

    async function submitFinding() {
      const res = await fetch("/api/v1/security/findings", {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({
          domain: document.getElementById("findingDomain").value,
          severity: document.getElementById("findingSeverity").value,
          title: document.getElementById("findingTitle").value,
          description: document.getElementById("findingDesc").value
        })
      });
      if (!res.ok) {
        const err = await res.json();
        document.getElementById("statusBanner").textContent = `Error: ${err.detail}`;
        return;
      }
      document.getElementById("findingTitle").value = "";
      document.getElementById("findingDesc").value = "";
      await refreshAll();
    }

    async function runRedaction() {
      const res = await fetch("/api/v1/security/redact", {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({ text: document.getElementById("redactInput").value })
      });
      const out = document.getElementById("redactOutput");
      if (res.ok) {
        const data = await res.json();
        out.textContent = `Redacted (${data.total_redactions} replacements):\\n${data.redacted_text}`;
      } else {
        const err = await res.json();
        out.textContent = `Error: ${err.detail}`;
      }
    }

    refreshAll();
  </script>
</body>
</html>
"""


@security_ui_router.get("/security", response_class=HTMLResponse)
@security_ui_router.get("/ui/security", response_class=HTMLResponse)
def security_governance_ui() -> HTMLResponse:
    return HTMLResponse(content=SECURITY_UI_HTML)
