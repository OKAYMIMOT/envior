import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  CircleDashed,
  Clock,
  FileText,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  XCircle,
} from "lucide-react";
import {
  CanonicalVerificationStatus,
  VerificationCenterSnapshot,
  VerificationEvidenceItem,
  fetchProjectVerificationCenter,
  recordVerificationWaiver,
} from "../api/client";

interface VerificationCenterViewProps {
  projectId: string | null;
  projectName?: string;
  onNotify?: (msg: string) => void;
  onError?: (msg: string) => void;
}

const STATUS_META: Record<
  CanonicalVerificationStatus,
  { label: string; color: string; bg: string; icon: React.ReactNode }
> = {
  PASS: {
    label: "PASS",
    color: "var(--evidence-verified, #10b981)",
    bg: "rgba(16, 185, 129, 0.14)",
    icon: <CheckCircle2 size={12} aria-hidden="true" />,
  },
  FAIL: {
    label: "FAIL",
    color: "var(--evidence-failed, #f43f5e)",
    bg: "rgba(244, 63, 94, 0.14)",
    icon: <XCircle size={12} aria-hidden="true" />,
  },
  NOT_RUN: {
    label: "NOT_RUN",
    color: "var(--text-secondary, #a1a8b3)",
    bg: "rgba(107, 114, 128, 0.2)",
    icon: <CircleDashed size={12} aria-hidden="true" />,
  },
  BLOCKED: {
    label: "BLOCKED",
    color: "var(--evidence-blocked, #f43f5e)",
    bg: "rgba(244, 63, 94, 0.14)",
    icon: <Ban size={12} aria-hidden="true" />,
  },
  WAIVED: {
    label: "WAIVED",
    color: "var(--amber, #d97706)",
    bg: "rgba(217, 119, 6, 0.16)",
    icon: <AlertTriangle size={12} aria-hidden="true" />,
  },
  STALE: {
    label: "STALE",
    color: "var(--evidence-stale, #eab308)",
    bg: "rgba(234, 179, 8, 0.16)",
    icon: <Clock size={12} aria-hidden="true" />,
  },
};

function toCanonical(raw: string): CanonicalVerificationStatus {
  const upper = raw.toUpperCase();
  if (upper === "PASSED" || upper === "PASS") return "PASS";
  if (upper === "FAILED" || upper === "FAIL") return "FAIL";
  if (upper === "BLOCKED") return "BLOCKED";
  if (upper === "WAIVED") return "WAIVED";
  if (upper === "STALE") return "STALE";
  return "NOT_RUN";
}

function StatusPill({ status }: { status: CanonicalVerificationStatus }) {
  const meta = STATUS_META[status];
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 5,
        padding: "2px 9px",
        borderRadius: 999,
        fontSize: 11,
        fontWeight: 600,
        fontFamily: "var(--font-mono)",
        color: meta.color,
        background: meta.bg,
        border: `1px solid ${meta.color}`,
      }}
    >
      {meta.icon}
      {meta.label}
    </span>
  );
}

export function VerificationCenterView({
  projectId,
  projectName,
  onNotify,
  onError,
}: VerificationCenterViewProps) {
  const [snapshot, setSnapshot] = useState<VerificationCenterSnapshot | null>(null);
  const [loading, setLoading] = useState(false);
  const [statusFilter, setStatusFilter] = useState<CanonicalVerificationStatus | "ALL">("ALL");
  const [evidenceFilter, setEvidenceFilter] = useState<string>("all");
  const [selectedEvidence, setSelectedEvidence] = useState<VerificationEvidenceItem | null>(null);
  const [waiverTarget, setWaiverTarget] = useState("");
  const [waiverReason, setWaiverReason] = useState("");
  const [waiverApprover, setWaiverApprover] = useState("release-reviewer");
  const [submittingWaiver, setSubmittingWaiver] = useState(false);

  const effectiveProjectId = projectId || "default-project";

  const loadSnapshot = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchProjectVerificationCenter(effectiveProjectId);
      setSnapshot(data);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to load verification center.";
      onError?.(msg);
    } finally {
      setLoading(false);
    }
  }, [effectiveProjectId, onError]);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot]);

  const handleRecordWaiver = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!snapshot || !waiverTarget.trim() || waiverReason.trim().length < 5) return;
    setSubmittingWaiver(true);
    try {
      const updated = await recordVerificationWaiver(snapshot.session_id, {
        target_id: waiverTarget.trim(),
        scope_type: "gate",
        approved_by: waiverApprover.trim() || "release-reviewer",
        reason: waiverReason.trim(),
      });
      setSnapshot(updated);
      setWaiverTarget("");
      setWaiverReason("");
      onNotify?.(`Recorded waiver for gate '${waiverTarget.trim()}'.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Waiver rejected by server policy.";
      onError?.(msg);
    } finally {
      setSubmittingWaiver(false);
    }
  };

  if (loading && !snapshot) {
    return (
      <div className="card" style={{ padding: 24 }}>
        <p style={{ margin: 0, color: "var(--text-secondary)" }}>
          Loading independent verification evidence for {projectName || effectiveProjectId}...
        </p>
      </div>
    );
  }

  if (!snapshot) {
    return (
      <div className="card" style={{ padding: 24 }}>
        <p style={{ margin: 0, color: "var(--text-secondary)" }}>
          No verification center data available.
        </p>
      </div>
    );
  }

  const filteredGates = snapshot.gates.filter(
    (g) => statusFilter === "ALL" || g.canonical_status === statusFilter
  );
  const filteredEvidence = snapshot.evidence_items.filter(
    (item) => evidenceFilter === "all" || item.kind === evidenceFilter
  );

  const isBaselineSession = snapshot.session_id.startsWith("vc-baseline-");
  const env = snapshot.environment_identity;

  return (
    <section
      aria-label="Verification Center"
      style={{ display: "flex", flexDirection: "column", gap: 16 }}
    >
      {/* Header & Environment/Build Identity */}
      <div
        className="card"
        style={{
          padding: 18,
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-start",
          gap: 16,
          flexWrap: "wrap",
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>
              Verification Center — {projectName || snapshot.project_slug}
            </h2>
            {snapshot.is_simulated && (
              <span className="badge badge-amber" aria-label="Simulated verification data">
                SIMULATED
              </span>
            )}
          </div>
          <div
            style={{
              marginTop: 6,
              fontSize: 12,
              color: "var(--text-secondary)",
              fontFamily: "var(--font-mono)",
              display: "flex",
              gap: 14,
              flexWrap: "wrap",
            }}
          >
            <span>Session: {snapshot.session_id}</span>
            <span>Commit: {env?.commit_sha || "unknown"}</span>
            <span>Build: {env?.build_id || "unknown"}</span>
            <span>Env: {env?.environment_name || "sandbox"}</span>
          </div>
        </div>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => void loadSnapshot()}
          disabled={loading}
        >
          <RefreshCw size={13} /> {loading ? "Refreshing..." : "Refresh Evidence"}
        </button>
      </div>

      {/* Honest Release Readiness Banner */}
      <div
        className="card"
        role="status"
        style={{
          padding: 16,
          borderLeft: `4px solid ${
            snapshot.readiness.is_ready
              ? "var(--emerald, #10b981)"
              : snapshot.readiness.critical_failures_present
              ? "var(--rose, #f43f5e)"
              : "var(--amber, #d97706)"
          }`,
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 12,
            flexWrap: "wrap",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            {snapshot.readiness.is_ready ? (
              <ShieldCheck size={18} color="var(--emerald, #10b981)" aria-hidden="true" />
            ) : (
              <ShieldAlert size={18} color="var(--rose, #f43f5e)" aria-hidden="true" />
            )}
            <strong style={{ fontSize: 14 }}>{snapshot.readiness.headline}</strong>
          </div>
          {snapshot.readiness.aggregate_score_suppressed ? (
            <StatusPill status="FAIL" />
          ) : (
            <span style={{ fontFamily: "var(--font-mono)", fontSize: 12, color: "var(--text-secondary)" }}>
              Pass rate: {snapshot.readiness.pass_rate_pct ?? 0}%
            </span>
          )}
        </div>
        {snapshot.readiness.suppression_reason && (
          <p style={{ margin: "6px 0 0", fontSize: 12, color: "var(--text-secondary)" }}>
            {snapshot.readiness.suppression_reason}
          </p>
        )}
      </div>

      {/* Six-State Canonical Status Strip (Never collapses NOT_RUN/BLOCKED/WAIVED/STALE into PASS) */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))",
          gap: 10,
        }}
      >
        {(
          [
            ["PASS", snapshot.gate_counts.passed],
            ["FAIL", snapshot.gate_counts.failed],
            ["NOT_RUN", snapshot.gate_counts.not_run],
            ["BLOCKED", snapshot.gate_counts.blocked],
            ["WAIVED", snapshot.gate_counts.waived],
            ["STALE", snapshot.gate_counts.stale],
          ] as Array<[CanonicalVerificationStatus, number]>
        ).map(([status, count]) => (
          <button
            key={status}
            type="button"
            className="card"
            onClick={() => setStatusFilter(statusFilter === status ? "ALL" : status)}
            aria-pressed={statusFilter === status}
            style={{
              padding: 12,
              textAlign: "left",
              cursor: "pointer",
              borderColor:
                statusFilter === status ? STATUS_META[status].color : "var(--border-subtle)",
            }}
          >
            <StatusPill status={status} />
            <div
              style={{
                marginTop: 8,
                fontSize: 22,
                fontWeight: 700,
                fontFamily: "var(--font-mono)",
              }}
            >
              {count}
            </div>
          </button>
        ))}
      </div>

      {/* Independent Quality Gates & Evidence Contracts */}
      <div className="card" style={{ padding: 18 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: 12,
            flexWrap: "wrap",
            gap: 8,
          }}
        >
          <h3 style={{ margin: 0, fontSize: 14, fontWeight: 600 }}>
            Independent Quality Gates &amp; Reproducibility ({filteredGates.length})
          </h3>
          {statusFilter !== "ALL" && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setStatusFilter("ALL")}
            >
              Clear Filter ({statusFilter})
            </button>
          )}
        </div>
        <div style={{ overflowX: "auto" }}>
          <table className="table">
            <thead>
              <tr>
                <th>Gate</th>
                <th>Status</th>
                <th>Evidence Contract &amp; Summary</th>
                <th>Tool / Agent &amp; Reproducibility</th>
              </tr>
            </thead>
            <tbody>
              {filteredGates.map((gate) => (
                <tr key={gate.gate_id}>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 12, fontWeight: 600 }}>
                    {gate.gate_id}
                    {gate.mandatory && (
                      <div style={{ fontSize: 10, color: "var(--text-muted)", fontWeight: 400 }}>
                        mandatory{gate.waivable ? " · waivable" : " · non-waivable"}
                      </div>
                    )}
                  </td>
                  <td>
                    <StatusPill status={gate.canonical_status} />
                  </td>
                  <td style={{ fontSize: 12.5 }}>
                    <div>{gate.evidence_summary}</div>
                    {gate.evidence_contract && (
                      <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
                        Contract: {gate.evidence_contract.scope_description}
                      </div>
                    )}
                  </td>
                  <td style={{ fontFamily: "var(--font-mono)", fontSize: 11.5 }}>
                    <div>
                      {gate.tool_name || gate.agent_actor || "independent-verifier"}
                      {gate.tool_version ? ` v${gate.tool_version}` : ""}
                    </div>
                    {gate.reproducibility?.command && (
                      <div
                        style={{
                          marginTop: 4,
                          color: "var(--text-secondary)",
                          display: "flex",
                          alignItems: "center",
                          gap: 4,
                        }}
                      >
                        <Terminal size={11} aria-hidden="true" />
                        <code>{gate.reproducibility.command}</code>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Requirement-to-Gate Traceability Matrix */}
      {snapshot.requirement_matrix.length > 0 && (
        <div className="card" style={{ padding: 18 }}>
          <h3 style={{ margin: "0 0 12px", fontSize: 14, fontWeight: 600 }}>
            Requirements &amp; Acceptance Criteria Matrix
          </h3>
          <div style={{ overflowX: "auto" }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Req ID</th>
                  <th>Requirement</th>
                  <th>Status</th>
                  <th>Gate Cells</th>
                  <th>Rationale</th>
                </tr>
              </thead>
              <tbody>
                {snapshot.requirement_matrix.map((row) => (
                  <tr key={row.requirement_id}>
                    <td style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
                      {row.requirement_id}
                    </td>
                    <td style={{ fontSize: 12.5 }}>
                      <strong>{row.title}</strong>
                      {row.acceptance_criteria.length > 0 && (
                        <ul style={{ margin: "4px 0 0", paddingLeft: 16, color: "var(--text-secondary)", fontSize: 11.5 }}>
                          {row.acceptance_criteria.map((ac, idx) => (
                            <li key={idx}>{ac}</li>
                          ))}
                        </ul>
                      )}
                    </td>
                    <td>
                      <StatusPill status={toCanonical(row.overall_state)} />
                    </td>
                    <td>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        {row.gate_cells.map((cell) => (
                          <span
                            key={`${row.requirement_id}-${cell.gate_id}`}
                            style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}
                          >
                            {cell.gate_id}: <StatusPill status={toCanonical(cell.state)} />
                          </span>
                        ))}
                      </div>
                    </td>
                    <td style={{ fontSize: 12, color: "var(--text-secondary)" }}>{row.rationale}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Evidence Viewer & Waivers/Risks Grid */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
          gap: 16,
        }}
      >
        {/* Evidence Artifacts */}
        <div className="card" style={{ padding: 18 }}>
          <h3 style={{ margin: "0 0 10px", fontSize: 14, fontWeight: 600 }}>
            Evidence Artifacts ({filteredEvidence.length})
          </h3>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 12 }}>
            {["all", "screenshot", "trace", "log", "report"].map((kind) => (
              <button
                key={kind}
                type="button"
                className={`btn btn-sm ${evidenceFilter === kind ? "btn-primary" : ""}`}
                onClick={() => setEvidenceFilter(kind)}
              >
                {kind}
              </button>
            ))}
          </div>
          {filteredEvidence.length === 0 ? (
            <p style={{ margin: 0, fontSize: 12.5, color: "var(--text-muted)" }}>
              No independent verifier artifacts recorded for this filter.
            </p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {filteredEvidence.map((item) => (
                <div
                  key={item.artifact_id}
                  style={{
                    padding: 10,
                    borderRadius: 8,
                    border: "1px solid var(--border-subtle)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: 8,
                  }}
                >
                  <div style={{ fontSize: 12.5 }}>
                    <FileText size={13} style={{ verticalAlign: "middle", marginRight: 6 }} />
                    <strong>{item.name}</strong>
                    <span style={{ marginLeft: 8, fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--text-muted)" }}>
                      {item.gate_id} · {item.kind}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => setSelectedEvidence(item)}
                  >
                    Inspect
                  </button>
                </div>
              ))}
            </div>
          )}
          {selectedEvidence && (
            <div
              style={{
                marginTop: 12,
                padding: 12,
                borderRadius: 8,
                background: "var(--bg-elevated, #22262e)",
                border: "1px solid var(--border-strong, #363c48)",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong style={{ fontFamily: "var(--font-mono)", fontSize: 12 }}>
                  {selectedEvidence.name}
                </strong>
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => setSelectedEvidence(null)}
                >
                  Close
                </button>
              </div>
              <div style={{ fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
                SHA-256: {selectedEvidence.sha256}
              </div>
              <pre
                style={{
                  margin: "8px 0 0",
                  fontSize: 11.5,
                  whiteSpace: "pre-wrap",
                  fontFamily: "var(--font-mono)",
                }}
              >
                {selectedEvidence.preview_text}
              </pre>
            </div>
          )}
        </div>

        {/* Waivers, Approvals & Unresolved Risks */}
        <div className="card" style={{ padding: 18 }}>
          <h3 style={{ margin: "0 0 10px", fontSize: 14, fontWeight: 600 }}>
            Waivers, Approvals &amp; Unresolved Risks
          </h3>
          {snapshot.waiver_records.length > 0 && (
            <div style={{ marginBottom: 12 }}>
              <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase", marginBottom: 6 }}>
                Recorded Waivers
              </div>
              {snapshot.waiver_records.map((w) => (
                <div
                  key={w.waiver_id}
                  style={{
                    padding: 8,
                    borderRadius: 8,
                    border: "1px solid var(--border-subtle)",
                    marginBottom: 6,
                    fontSize: 12,
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong style={{ fontFamily: "var(--font-mono)" }}>{w.target_id}</strong>
                    <StatusPill status="WAIVED" />
                  </div>
                  <div style={{ color: "var(--text-secondary)", marginTop: 4 }}>{w.reason}</div>
                  <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 2 }}>
                    Approved by {w.approved_by} · Expires {w.expires_at}
                  </div>
                </div>
              ))}
            </div>
          )}

          {snapshot.unresolved_risks.length > 0 && (
            <div style={{ marginBottom: 12 }}>
              <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase", marginBottom: 6 }}>
                Unresolved Risks
              </div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: "var(--text-secondary)" }}>
                {snapshot.unresolved_risks.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>
          )}

          <form onSubmit={(e) => void handleRecordWaiver(e)} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ fontSize: 11, color: "var(--text-muted)", textTransform: "uppercase" }}>
              Record Gate Waiver (Server-Policy Enforced)
            </div>
            <input
              type="text"
              placeholder="Gate ID (e.g. performance_slo)"
              value={waiverTarget}
              onChange={(e) => setWaiverTarget(e.target.value)}
              disabled={isBaselineSession || submittingWaiver}
              aria-label="Waiver target gate ID"
              className="input"
            />
            <input
              type="text"
              placeholder="Approver identity"
              value={waiverApprover}
              onChange={(e) => setWaiverApprover(e.target.value)}
              disabled={isBaselineSession || submittingWaiver}
              aria-label="Waiver approver"
              className="input"
            />
            <input
              type="text"
              placeholder="Explicit rationale (min 5 chars)"
              value={waiverReason}
              onChange={(e) => setWaiverReason(e.target.value)}
              disabled={isBaselineSession || submittingWaiver}
              aria-label="Waiver rationale"
              className="input"
            />
            <button
              type="submit"
              className="btn btn-sm"
              disabled={isBaselineSession || submittingWaiver || !waiverTarget.trim() || waiverReason.trim().length < 5}
              title={
                isBaselineSession
                  ? "Run an independent verification session before recording waivers."
                  : "Record scoped waiver with rationale"
              }
            >
              {submittingWaiver ? "Recording..." : "Record Scoped Waiver"}
            </button>
          </form>
        </div>
      </div>
    </section>
  );
}
