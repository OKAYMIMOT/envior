import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import { API_BASE } from "../api/client";

interface CICheckItem {
  suite: string;
  status: string;
  required: boolean;
  command: string;
  duration_ms: number;
  silent_skip_violation: boolean;
  evidence_ref: string;
}

interface CapabilityTruthItem {
  capability_id: string;
  name: string;
  pillar: string;
  status: string;
  evidence_refs: string[];
  notes: string;
}

interface DefectItem {
  defect_id: string;
  title: string;
  module: string;
  severity: string;
  status: string;
  reproduction_command: string;
}

interface SchemaAuditItem {
  table_name: string;
  migration_version: string;
  tenant_owned: boolean;
  rls_enforced: boolean;
  has_runtime_ddl: boolean;
  compliant: boolean;
}

interface StabilizationSnapshot {
  generated_at: string;
  phase: string;
  pr: string;
  exit_gate: {
    ready: boolean;
    ci_green: boolean;
    silent_skip_violations: number;
    missing_required_suites: string[];
    open_critical_defects: number;
    schema_violations: number;
    sandbox_ready: boolean;
    blockers: string[];
  };
  ci_checks: CICheckItem[];
  capabilities: CapabilityTruthItem[];
  defects: DefectItem[];
  schema_audits: SchemaAuditItem[];
  pilot_sandbox: {
    fictional_data_labeled: boolean;
    sqlite_seed_verified: boolean;
    postgres_seed_verified: boolean;
    idempotent_reset_verified: boolean;
    tenant_scoped: boolean;
    ready: boolean;
  };
}

export function StabilizationCenterView() {
  const [snapshot, setSnapshot] = useState<StabilizationSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSnapshot = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(`${API_BASE}/api/v1/stabilization/snapshot`);
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const data: StabilizationSnapshot = await resp.json();
      setSnapshot(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load stabilization snapshot");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 20, fontWeight: 600 }}>
            Phase 1 — Stabilization &amp; Evidence Governance
          </h2>
          <p style={{ margin: "4px 0 0", fontSize: 13, opacity: 0.75 }}>
            CI baseline, no-silent-skip enforcement, repository truth inventory, defect register, and schema governance (PR 1.1).
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadSnapshot()}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "8px 14px",
            borderRadius: 8,
            border: "1px solid var(--border, #2e2925)",
            background: "var(--surface, #1b1917)",
            color: "inherit",
            cursor: "pointer",
            fontSize: 13,
          }}
        >
          <RefreshCw size={14} />
          Refresh
        </button>
      </div>

      {loading && <div style={{ fontSize: 13, opacity: 0.75 }}>Loading stabilization snapshot...</div>}
      {error && (
        <div style={{ padding: 12, borderRadius: 8, border: "1px solid #9b2c2c", color: "#f87171", fontSize: 13 }}>
          Failed to load stabilization governance data: {error}
        </div>
      )}

      {snapshot && (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 12 }}>
            <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <div style={{ fontSize: 12, opacity: 0.7 }}>Phase 1 Exit Gate</div>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 6, fontSize: 16, fontWeight: 600 }}>
                {snapshot.exit_gate.ready ? (
                  <>
                    <CheckCircle2 size={18} color="#22c55e" /> Ready
                  </>
                ) : (
                  <>
                    <AlertTriangle size={18} color="#f59e0b" /> Blocked ({snapshot.exit_gate.blockers.length})
                  </>
                )}
              </div>
            </div>
            <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <div style={{ fontSize: 12, opacity: 0.7 }}>Silent-Skip Violations</div>
              <div style={{ marginTop: 6, fontSize: 16, fontWeight: 600 }}>
                {snapshot.exit_gate.silent_skip_violations}
              </div>
            </div>
            <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <div style={{ fontSize: 12, opacity: 0.7 }}>Open Critical Defects</div>
              <div style={{ marginTop: 6, fontSize: 16, fontWeight: 600 }}>
                {snapshot.exit_gate.open_critical_defects}
              </div>
            </div>
            <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <div style={{ fontSize: 12, opacity: 0.7 }}>Schema Violations</div>
              <div style={{ marginTop: 6, fontSize: 16, fontWeight: 600 }}>
                {snapshot.exit_gate.schema_violations}
              </div>
            </div>
          </div>

          {snapshot.exit_gate.blockers.length > 0 && (
            <div style={{ padding: 14, borderRadius: 10, border: "1px solid #854d0e", background: "rgba(245, 158, 11, 0.08)" }}>
              <div style={{ fontWeight: 600, fontSize: 13, marginBottom: 6 }}>Phase 1 Exit Blockers</div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                {snapshot.exit_gate.blockers.map((b) => (
                  <li key={b}>{b}</li>
                ))}
              </ul>
            </div>
          )}

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 16 }}>
            <section style={{ padding: 16, borderRadius: 10, border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <h3 style={{ margin: "0 0 10px", fontSize: 15, display: "flex", alignItems: "center", gap: 6 }}>
                <ShieldCheck size={16} /> CI Check Suites
              </h3>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {snapshot.ci_checks.map((c) => (
                  <div
                    key={c.suite}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      padding: "8px 10px",
                      borderRadius: 6,
                      border: "1px solid var(--border, #2e2925)",
                      fontSize: 13,
                    }}
                  >
                    <div>
                      <strong>{c.suite}</strong>
                      <div style={{ fontSize: 11, opacity: 0.7 }}>{c.command || "no command"}</div>
                    </div>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                      {c.silent_skip_violation ? (
                        <XCircle size={14} color="#ef4444" />
                      ) : c.status === "pass" ? (
                        <CheckCircle2 size={14} color="#22c55e" />
                      ) : (
                        <AlertTriangle size={14} color="#f59e0b" />
                      )}
                      {c.silent_skip_violation ? "silent-skip violation" : c.status}
                    </span>
                  </div>
                ))}
              </div>
            </section>

            <section style={{ padding: 16, borderRadius: 10, border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <h3 style={{ margin: "0 0 10px", fontSize: 15 }}>Repository Truth Inventory</h3>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {snapshot.capabilities.map((cap) => (
                  <div
                    key={cap.capability_id}
                    style={{
                      padding: "8px 10px",
                      borderRadius: 6,
                      border: "1px solid var(--border, #2e2925)",
                      fontSize: 13,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                      <strong>{cap.name}</strong>
                      <span style={{ fontSize: 11, textTransform: "uppercase", opacity: 0.85 }}>{cap.status}</span>
                    </div>
                    <div style={{ fontSize: 11, opacity: 0.7, marginTop: 2 }}>{cap.notes}</div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </>
      )}
    </div>
  );
}
