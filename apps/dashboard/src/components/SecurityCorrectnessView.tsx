import { useEffect, useState } from "react";
import { Shield, Lock, KeyRound, EyeOff, RefreshCw, CheckCircle2, AlertTriangle } from "lucide-react";
import { API_BASE } from "../api/client";

interface SecurityCorrectnessSummary {
  pr: string;
  title: string;
  invariants: Record<string, boolean>;
  all_invariants_enforced: boolean;
  active_cross_org_grants: number;
  registered_secrets: number;
  denied_cross_tenant_attempts: number;
  blocked_weakening_attempts: number;
  total_log_redactions: number;
  audit_event_count: number;
}

interface SecurityAuditEvent {
  event_id: string;
  event_type: string;
  org_id: string;
  actor: string;
  outcome: string;
  detail: Record<string, unknown>;
  redactions_applied: number;
  created_at: string;
}

const ENDPOINT_BASE = `${API_BASE}/api/v1/security-correctness`;

export function SecurityCorrectnessView() {
  const [summary, setSummary] = useState<SecurityCorrectnessSummary | null>(null);
  const [auditEvents, setAuditEvents] = useState<SecurityAuditEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [sampleLog, setSampleLog] = useState(
    "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig api_key=sk-live-9999888877776666"
  );
  const [scrubResult, setScrubResult] = useState<string | null>(null);
  const [accessResult, setAccessResult] = useState<string | null>(null);

  async function loadData() {
    setLoading(true);
    setError(null);
    try {
      const [sumRes, audRes] = await Promise.all([
        fetch(`${ENDPOINT_BASE}/summary`),
        fetch(`${ENDPOINT_BASE}/audit?limit=15`),
      ]);
      if (!sumRes.ok) throw new Error(`Summary failed (${sumRes.status})`);
      if (!audRes.ok) throw new Error(`Audit failed (${audRes.status})`);
      setSummary(await sumRes.json());
      const audData = await audRes.json();
      setAuditEvents(audData.events ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load security correctness data");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadData();
  }, []);

  async function handleScrubLog() {
    try {
      const res = await fetch(`${ENDPOINT_BASE}/logs/scrub`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: sampleLog }),
      });
      const data = await res.json();
      setScrubResult(`${data.scrubbed_message} (${data.redactions_applied} redactions)`);
      await loadData();
    } catch {
      setScrubResult("Scrub request failed");
    }
  }

  async function handleTestCrossTenantDeny() {
    try {
      const res = await fetch(`${ENDPOINT_BASE}/tenant-access/evaluate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          actor_org_id: "org-alpha",
          record_org_id: "org-beta",
          resource_type: "donation_record",
          action: "read",
          actor: "dashboard-probe",
        }),
      });
      const data = await res.json();
      setAccessResult(`${data.allowed ? "ALLOWED" : "DENIED"}: ${data.reason}`);
      await loadData();
    } catch {
      setAccessResult("Evaluation request failed");
    }
  }

  return (
    <div style={{ padding: 24, display: "flex", flexDirection: "column", gap: 20 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: 8 }}>
            <Shield size={20} /> Security Correctness Gate (PR 1.10)
          </h2>
          <p style={{ margin: "4px 0 0", opacity: 0.75, fontSize: 13 }}>
            Tenant isolation, non-weakening RLS/Auth/MFA/CSRF/RBAC invariants, secret hashing, and bearer-token log scrubbing.
          </p>
        </div>
        <button onClick={() => void loadData()} disabled={loading} style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <RefreshCw size={14} /> Refresh
        </button>
      </div>

      {error && (
        <div style={{ padding: 12, borderRadius: 8, background: "rgba(239,68,68,0.12)", color: "#f87171" }}>
          <AlertTriangle size={14} style={{ marginRight: 6 }} />
          {error}
        </div>
      )}

      {summary && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 12 }}>
          <div style={{ padding: 14, borderRadius: 10, border: "1px solid rgba(148,163,184,0.2)" }}>
            <div style={{ fontSize: 12, opacity: 0.7 }}>Invariants Enforced</div>
            <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>
              {summary.all_invariants_enforced ? "5 / 5 ACTIVE" : "VIOLATION"}
            </div>
          </div>
          <div style={{ padding: 14, borderRadius: 10, border: "1px solid rgba(148,163,184,0.2)" }}>
            <div style={{ fontSize: 12, opacity: 0.7 }}>Cross-Tenant Denials</div>
            <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>{summary.denied_cross_tenant_attempts}</div>
          </div>
          <div style={{ padding: 14, borderRadius: 10, border: "1px solid rgba(148,163,184,0.2)" }}>
            <div style={{ fontSize: 12, opacity: 0.7 }}>Registered Secrets</div>
            <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>{summary.registered_secrets}</div>
          </div>
          <div style={{ padding: 14, borderRadius: 10, border: "1px solid rgba(148,163,184,0.2)" }}>
            <div style={{ fontSize: 12, opacity: 0.7 }}>Log Redactions</div>
            <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>{summary.total_log_redactions}</div>
          </div>
        </div>
      )}

      {summary && (
        <div style={{ padding: 16, borderRadius: 10, border: "1px solid rgba(148,163,184,0.2)" }}>
          <h3 style={{ margin: "0 0 10px", fontSize: 14, display: "flex", alignItems: "center", gap: 6 }}>
            <Lock size={15} /> Non-Weakening Security Invariants
          </h3>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
            {Object.entries(summary.invariants).map(([key, enabled]) => (
              <span
                key={key}
                style={{
                  padding: "6px 10px",
                  borderRadius: 999,
                  fontSize: 12,
                  background: enabled ? "rgba(34,197,94,0.14)" : "rgba(239,68,68,0.14)",
                  color: enabled ? "#4ade80" : "#f87171",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                }}
              >
                <CheckCircle2 size={13} /> {key}
              </span>
            ))}
          </div>
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 16 }}>
        <div style={{ padding: 16, borderRadius: 10, border: "1px solid rgba(148,163,184,0.2)" }}>
          <h3 style={{ margin: "0 0 8px", fontSize: 14, display: "flex", alignItems: "center", gap: 6 }}>
            <EyeOff size={15} /> Live Log &amp; Bearer Token Scrubber
          </h3>
          <input
            value={sampleLog}
            onChange={(e) => setSampleLog(e.target.value)}
            style={{ width: "100%", padding: 8, marginBottom: 8, borderRadius: 6 }}
          />
          <button onClick={() => void handleScrubLog()}>Scrub Sensitive Tokens</button>
          {scrubResult && <p style={{ marginTop: 8, fontSize: 12, fontFamily: "monospace" }}>{scrubResult}</p>}
        </div>

        <div style={{ padding: 16, borderRadius: 10, border: "1px solid rgba(148,163,184,0.2)" }}>
          <h3 style={{ margin: "0 0 8px", fontSize: 14, display: "flex", alignItems: "center", gap: 6 }}>
            <KeyRound size={15} /> Cross-Organization Isolation Probe
          </h3>
          <p style={{ margin: "0 0 10px", fontSize: 12, opacity: 0.75 }}>
            Verify that an ungranted read from org-alpha to org-beta is denied and audited.
          </p>
          <button onClick={() => void handleTestCrossTenantDeny()}>Run Cross-Tenant Probe</button>
          {accessResult && <p style={{ marginTop: 8, fontSize: 12, fontFamily: "monospace" }}>{accessResult}</p>}
        </div>
      </div>

      <div style={{ padding: 16, borderRadius: 10, border: "1px solid rgba(148,163,184,0.2)" }}>
        <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Redacted Security Audit Trail</h3>
        {auditEvents.length === 0 ? (
          <div style={{ fontSize: 13, opacity: 0.65 }}>No audit events recorded yet.</div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {auditEvents.map((ev) => (
              <div
                key={ev.event_id}
                style={{
                  padding: 10,
                  borderRadius: 8,
                  background: "rgba(148,163,184,0.08)",
                  fontSize: 12,
                  display: "flex",
                  justifyContent: "space-between",
                  gap: 12,
                }}
              >
                <span>
                  <strong>{ev.event_type}</strong> ({ev.org_id}) — {ev.outcome}
                </span>
                <span style={{ opacity: 0.7 }}>{ev.event_id}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
