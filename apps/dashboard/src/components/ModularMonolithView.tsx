import React, { useEffect, useState } from "react";
import { Boxes, CheckCircle2, AlertTriangle, ShieldCheck, Play, GitBranch } from "lucide-react";
import { API_BASE } from "../api/client";

interface InternalModule {
  module_id: string;
  name: string;
  pillar: string;
  description: string;
  public_interfaces: string[];
  allowed_dependencies: string[];
  owned_paths: string[];
  authoritative_for: string[];
}

interface BoundaryViolation {
  violation_id: string;
  kind: string;
  severity: string;
  source_module: string;
  target_module: string | null;
  file_path: string;
  line_number: number | null;
  detail: string;
  recommendation: string;
}

interface AuditReport {
  audit_id: string;
  timestamp: string;
  target_path: string;
  status: string;
  compliance_score: number;
  deployment_unit_count: number;
  violations: BoundaryViolation[];
  summary: string;
}

interface OverviewResponse {
  principle: string;
  policy_summary: string;
  authoritative_security_module: string;
  authoritative_tenant_module: string;
  registered_module_count: number;
  modules: InternalModule[];
  latest_audit: AuditReport | null;
}

interface SplitEvaluation {
  service_name: string;
  decision: "keep_monolith" | "justified_extraction";
  score: number;
  reasons_for_monolith: string[];
  reasons_for_extraction: string[];
  required_prerequisites: string[];
  recommendation: string;
}

export const ModularMonolithView: React.FC = () => {
  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [audit, setAudit] = useState<AuditReport | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [auditing, setAuditing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Split evaluator state
  const [serviceName, setServiceName] = useState("notification-service");
  const [indepScaling, setIndepScaling] = useState(false);
  const [hardIsolation, setHardIsolation] = useState(false);
  const [diffRuntime, setDiffRuntime] = useState(false);
  const [indepTeam, setIndepTeam] = useState(false);
  const [sharedDb, setSharedDb] = useState(true);
  const [stableContract, setStableContract] = useState(false);
  const [splitResult, setSplitResult] = useState<SplitEvaluation | null>(null);

  const loadOverview = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/modular-monolith/overview`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: OverviewResponse = await res.json();
      setOverview(data);
      if (data.latest_audit) setAudit(data.latest_audit);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load modular monolith overview");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadOverview();
  }, []);

  const handleRunAudit = async () => {
    setAuditing(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/modular-monolith/audit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const report: AuditReport = await res.json();
      setAudit(report);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Audit failed");
    } finally {
      setAuditing(false);
    }
  };

  const handleEvaluateSplit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await fetch(`${API_BASE}/api/v1/modular-monolith/check-split`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          service_name: serviceName,
          independent_scaling_required: indepScaling,
          hard_security_isolation_required: hardIsolation,
          different_runtime_required: diffRuntime,
          independent_team_release_cadence: indepTeam,
          shared_database_tables: sharedDb,
          stable_contract_defined: stableContract,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: SplitEvaluation = await res.json();
      setSplitResult(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Split evaluation failed");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      <div
        className="card"
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 12,
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Boxes size={20} style={{ color: "var(--accent)" }} />
            <h2 style={{ margin: 0, fontSize: 18 }}>PR 1.12 — Modular Monolith First</h2>
          </div>
          <p style={{ margin: "6px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
            {overview?.policy_summary ??
              "Keep the application deployable as a coherent modular monolith with explicit internal module boundaries and one authoritative security/tenant implementation."}
          </p>
        </div>
        <button
          onClick={handleRunAudit}
          disabled={auditing}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "8px 14px",
            borderRadius: 8,
            border: "1px solid var(--border-strong)",
            background: "var(--accent)",
            color: "#ffffff",
            cursor: auditing ? "wait" : "pointer",
            fontSize: 13,
            fontWeight: 500,
          }}
        >
          <Play size={14} />
          {auditing ? "Auditing..." : "Run Boundary Audit"}
        </button>
      </div>

      {error && (
        <div
          className="card"
          style={{ borderColor: "var(--rose)", color: "var(--rose)", fontSize: 13 }}
        >
          {error}
        </div>
      )}

      {/* KPI Strip */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
          gap: 14,
        }}
      >
        <div className="card">
          <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase" }}>
            Registered Modules
          </div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>
            {overview?.registered_module_count ?? 0}
          </div>
        </div>
        <div className="card">
          <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase" }}>
            Authoritative Security & Tenant
          </div>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 6,
              fontSize: 15,
              fontWeight: 600,
              marginTop: 8,
              color: "var(--emerald)",
            }}
          >
            <ShieldCheck size={16} />
            {overview?.authoritative_security_module ?? "platform_core"}
          </div>
        </div>
        <div className="card">
          <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase" }}>
            Compliance Score
          </div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>
            {audit ? `${audit.compliance_score}/100` : "Not run"}
          </div>
        </div>
        <div className="card">
          <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase" }}>
            Boundary Violations
          </div>
          <div
            style={{
              fontSize: 24,
              fontWeight: 700,
              marginTop: 4,
              color: audit && audit.violations.length > 0 ? "var(--amber)" : "var(--emerald)",
            }}
          >
            {audit ? audit.violations.length : 0}
          </div>
        </div>
      </div>

      {/* Registered Internal Modules */}
      <div className="card">
        <h3 style={{ margin: "0 0 12px", fontSize: 15 }}>Internal Module Boundaries</h3>
        {loading ? (
          <div style={{ color: "var(--text-secondary)", fontSize: 13 }}>Loading module registry...</div>
        ) : (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 12 }}>
            {overview?.modules.map((mod) => (
              <div
                key={mod.module_id}
                style={{
                  padding: 12,
                  borderRadius: 8,
                  border: "1px solid var(--border-subtle)",
                  background: "var(--bg-elevated)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 14 }}>{mod.name}</strong>
                  <code style={{ fontSize: 11, color: "var(--text-muted)" }}>{mod.module_id}</code>
                </div>
                <p style={{ margin: "6px 0", fontSize: 12, color: "var(--text-secondary)" }}>
                  {mod.description}
                </p>
                <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  Allowed deps:{" "}
                  {mod.allowed_dependencies.length > 0 ? mod.allowed_dependencies.join(", ") : "None (Core)"}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Audit Results */}
      {audit && (
        <div className="card">
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
            {audit.status === "compliant" ? (
              <CheckCircle2 size={18} style={{ color: "var(--emerald)" }} />
            ) : (
              <AlertTriangle size={18} style={{ color: "var(--amber)" }} />
            )}
            <h3 style={{ margin: 0, fontSize: 15 }}>Latest Boundary Audit — {audit.summary}</h3>
          </div>
          {audit.violations.length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--emerald)" }}>
              No boundary violations or duplicated security/tenant logic detected.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {audit.violations.slice(0, 10).map((v) => (
                <div
                  key={v.violation_id}
                  style={{
                    padding: 10,
                    borderRadius: 8,
                    border: "1px solid var(--border-subtle)",
                    fontSize: 12,
                  }}
                >
                  <strong>
                    [{v.severity.toUpperCase()}] {v.kind}
                  </strong>{" "}
                  — <code>{v.file_path}</code>
                  {v.line_number ? `:${v.line_number}` : ""}
                  <div style={{ color: "var(--text-secondary)", marginTop: 4 }}>{v.detail}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Microservice Split Evaluator */}
      <div className="card">
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
          <GitBranch size={16} style={{ color: "var(--accent)" }} />
          <h3 style={{ margin: 0, fontSize: 15 }}>Microservice Split Gate Evaluator</h3>
        </div>
        <form onSubmit={handleEvaluateSplit} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <input
            type="text"
            value={serviceName}
            onChange={(e) => setServiceName(e.target.value)}
            placeholder="Proposed service name"
            style={{
              padding: "8px 10px",
              borderRadius: 6,
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-canvas)",
              color: "var(--text-primary)",
              maxWidth: 320,
            }}
          />
          <div style={{ display: "flex", flexWrap: "wrap", gap: 14, fontSize: 13 }}>
            <label>
              <input type="checkbox" checked={indepScaling} onChange={(e) => setIndepScaling(e.target.checked)} />{" "}
              Independent scaling proven
            </label>
            <label>
              <input type="checkbox" checked={hardIsolation} onChange={(e) => setHardIsolation(e.target.checked)} />{" "}
              Hard security isolation required
            </label>
            <label>
              <input type="checkbox" checked={diffRuntime} onChange={(e) => setDiffRuntime(e.target.checked)} />{" "}
              Different runtime required
            </label>
            <label>
              <input type="checkbox" checked={indepTeam} onChange={(e) => setIndepTeam(e.target.checked)} />{" "}
              Independent team release cadence
            </label>
            <label>
              <input type="checkbox" checked={sharedDb} onChange={(e) => setSharedDb(e.target.checked)} />{" "}
              Shares database tables
            </label>
            <label>
              <input type="checkbox" checked={stableContract} onChange={(e) => setStableContract(e.target.checked)} />{" "}
              Stable versioned contract defined
            </label>
          </div>
          <div>
            <button
              type="submit"
              style={{
                padding: "7px 14px",
                borderRadius: 8,
                border: "1px solid var(--border-strong)",
                background: "var(--bg-elevated)",
                color: "var(--text-primary)",
                cursor: "pointer",
                fontSize: 13,
              }}
            >
              Evaluate Split Proposal
            </button>
          </div>
        </form>
        {splitResult && (
          <div
            style={{
              marginTop: 12,
              padding: 12,
              borderRadius: 8,
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-elevated)",
              fontSize: 13,
            }}
          >
            <div>
              <strong>Decision:</strong>{" "}
              <span
                style={{
                  color: splitResult.decision === "keep_monolith" ? "var(--emerald)" : "var(--amber)",
                  fontWeight: 600,
                }}
              >
                {splitResult.decision === "keep_monolith" ? "KEEP IN MODULAR MONOLITH" : "EXTRACTION JUSTIFIED"}
              </span>{" "}
              (score {splitResult.score}/100)
            </div>
            <p style={{ margin: "6px 0 0", color: "var(--text-secondary)" }}>{splitResult.recommendation}</p>
          </div>
        )}
      </div>
    </div>
  );
};
