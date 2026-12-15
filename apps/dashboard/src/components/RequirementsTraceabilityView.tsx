import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  GitBranch,
  History,
  Link2,
  Search,
  ShieldCheck,
} from "lucide-react";
import { StatePanel, StatusBadge, type CanonicalStatus } from "./ui";

export type RequirementCategory =
  | "functional"
  | "non_functional"
  | "security"
  | "data"
  | "ux"
  | "integration"
  | "operational"
  | "constraint";

export type RequirementLifecycleStatus =
  | "proposed"
  | "accepted"
  | "in_progress"
  | "implemented"
  | "verified"
  | "blocked"
  | "waived"
  | "rejected";

export interface AcceptanceCriterionItem {
  id: string;
  description: string;
  status: "not_run" | "passed" | "failed" | "blocked";
  evidence_ids: string[];
  notes: string;
}

export interface RequirementChangeEvent {
  event_id: string;
  revision: number;
  timestamp: string;
  actor: string;
  summary: string;
  changed_fields: string[];
}

export interface TraceabilityLinks {
  blueprint_node_ids: string[];
  design_decision_ids: string[];
  code_change_refs: string[];
  test_refs: string[];
  evidence_ids: string[];
}

export interface RequirementRecord {
  id: string;
  project_id: string;
  title: string;
  description: string;
  rationale: string;
  category: RequirementCategory;
  priority: "must" | "should" | "could" | "wont";
  source: string;
  status: RequirementLifecycleStatus;
  ui_status: CanonicalStatus;
  blocked_reason: string;
  owner: string;
  tags: string[];
  dependency_ids: string[];
  acceptance_criteria: AcceptanceCriterionItem[];
  links: TraceabilityLinks;
  revision: number;
  created_at: string;
  updated_at: string;
  change_history: RequirementChangeEvent[];
}

export interface TraceabilityMatrixRow {
  requirement_id: string;
  title: string;
  category: RequirementCategory;
  priority: string;
  status: RequirementLifecycleStatus;
  ui_status: CanonicalStatus;
  design_links_count: number;
  blueprint_nodes_count: number;
  code_refs_count: number;
  test_refs_count: number;
  evidence_count: number;
  acceptance_passed: number;
  acceptance_total: number;
  can_verify: boolean;
  verification_blockers: string[];
  traceability_gaps: string[];
  fully_traced: boolean;
}

export interface RequirementsSummary {
  project_id: string;
  total: number;
  verified_count: number;
  unverified_count: number;
  blocked_count: number;
  in_progress_count: number;
  proposed_count: number;
  accepted_count: number;
  implemented_unverified_count: number;
  waived_count: number;
  rejected_count: number;
  fully_traced_count: number;
  traceability_coverage_pct: number;
  source_of_truth: string;
  last_checked_at: string;
}

export interface ChangeImpactReport {
  project_id: string;
  requirement_id: string;
  requirement_title: string;
  proposed_change_summary: string;
  severity: "low" | "medium" | "high" | "critical";
  direct_dependent_requirement_ids: string[];
  transitive_dependent_requirement_ids: string[];
  affected_blueprint_node_ids: string[];
  affected_design_decision_ids: string[];
  affected_code_change_refs: string[];
  affected_test_refs: string[];
  stale_evidence_ids: string[];
  requires_reverification: boolean;
  recommended_actions: string[];
  computed_at: string;
}

export interface RequirementsTraceabilityViewProps {
  projectId: string;
  apiBaseUrl?: string;
}

const CATEGORIES: RequirementCategory[] = [
  "functional",
  "non_functional",
  "security",
  "data",
  "ux",
  "integration",
  "operational",
  "constraint",
];

const STATUSES: RequirementLifecycleStatus[] = [
  "proposed",
  "accepted",
  "in_progress",
  "implemented",
  "verified",
  "blocked",
  "waived",
  "rejected",
];

/**
 * UI-08 — Requirements & Traceability workspace view (Master Spec Section 7.2).
 * Connects directly to authoritative `/api/v1/ux/requirements/{projectId}` routes.
 * Never fabricates verification or traceability state.
 */
export const RequirementsTraceabilityView: React.FC<
  RequirementsTraceabilityViewProps
> = ({ projectId, apiBaseUrl = "" }) => {
  const [requirements, setRequirements] = useState<RequirementRecord[]>([]);
  const [matrix, setMatrix] = useState<TraceabilityMatrixRow[]>([]);
  const [summary, setSummary] = useState<RequirementsSummary | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"list" | "matrix">("list");

  const [query, setQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [unverifiedOnly, setUnverifiedOnly] = useState(false);
  const [blockedOnly, setBlockedOnly] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [impactReport, setImpactReport] = useState<ChangeImpactReport | null>(
    null
  );
  const [impactLoading, setImpactLoading] = useState(false);

  const loadRequirements = useCallback(async () => {
    if (!projectId) return;
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (query.trim()) params.set("query", query.trim());
      if (categoryFilter) params.set("category", categoryFilter);
      if (statusFilter) params.set("status", statusFilter);
      if (unverifiedOnly) params.set("unverified_only", "true");
      if (blockedOnly) params.set("blocked_only", "true");

      const qs = params.toString();
      const url = `${apiBaseUrl}/api/v1/ux/requirements/${encodeURIComponent(
        projectId
      )}${qs ? `?${qs}` : ""}`;
      const res = await fetch(url);
      if (!res.ok) {
        throw new Error(`Requirements request failed (${res.status})`);
      }
      const data = await res.json();
      setRequirements(data.requirements ?? []);
      setMatrix(data.traceability_matrix ?? []);
      setSummary(data.summary ?? null);
      if (
        data.requirements?.length &&
        !data.requirements.some((r: RequirementRecord) => r.id === selectedId)
      ) {
        setSelectedId(data.requirements[0].id);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load requirements."
      );
    } finally {
      setLoading(false);
    }
  }, [
    apiBaseUrl,
    blockedOnly,
    categoryFilter,
    projectId,
    query,
    selectedId,
    statusFilter,
    unverifiedOnly,
  ]);

  useEffect(() => {
    void loadRequirements();
  }, [loadRequirements]);

  const selectedRequirement = useMemo(
    () => requirements.find((r) => r.id === selectedId) ?? null,
    [requirements, selectedId]
  );

  const selectedMatrixRow = useMemo(
    () => matrix.find((m) => m.requirement_id === selectedId) ?? null,
    [matrix, selectedId]
  );

  const handleAnalyzeImpact = async (reqId: string) => {
    setImpactLoading(true);
    try {
      const url = `${apiBaseUrl}/api/v1/ux/requirements/${encodeURIComponent(
        projectId
      )}/${encodeURIComponent(reqId)}/impact`;
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          proposed_change_summary: "Inspect downstream change impact",
        }),
      });
      if (!res.ok) {
        throw new Error(`Change-impact request failed (${res.status})`);
      }
      const report: ChangeImpactReport = await res.json();
      setImpactReport(report);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to compute change impact."
      );
    } finally {
      setImpactLoading(false);
    }
  };

  return (
    <section
      className="requirements-workspace"
      aria-label="Requirements and Traceability"
      style={{ display: "flex", flexDirection: "column", gap: "16px" }}
    >
      {/* Summary KPI strip */}
      {summary && (
        <div
          className="kpi-grid"
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))",
            gap: "12px",
          }}
        >
          <div className="card">
            <div className="kpi-label">Total Requirements</div>
            <div className="kpi-value">{summary.total}</div>
          </div>
          <div className="card">
            <div className="kpi-label">Verified (Evidence-Backed)</div>
            <div className="kpi-value">{summary.verified_count}</div>
          </div>
          <div className="card">
            <div className="kpi-label">Unverified</div>
            <div className="kpi-value">{summary.unverified_count}</div>
          </div>
          <div className="card">
            <div className="kpi-label">Blocked</div>
            <div className="kpi-value">{summary.blocked_count}</div>
          </div>
          <div className="card">
            <div className="kpi-label">Traceability Coverage</div>
            <div className="kpi-value">
              {summary.traceability_coverage_pct}%
            </div>
          </div>
        </div>
      )}

      {/* Search, filter & view-mode toolbar */}
      <div
        className="card"
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: "10px",
        }}
      >
        <label
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "6px",
            flex: "1 1 220px",
          }}
        >
          <Search size={14} aria-hidden={true} />
          <input
            type="search"
            className="input"
            placeholder="Search ID, title, rationale, owner, tags..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            aria-label="Search requirements"
            style={{ width: "100%" }}
          />
        </label>

        <select
          className="input"
          aria-label="Filter by category"
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
        >
          <option value="">All categories</option>
          {CATEGORIES.map((cat) => (
            <option key={cat} value={cat}>
              {cat}
            </option>
          ))}
        </select>

        <select
          className="input"
          aria-label="Filter by lifecycle status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="">All statuses</option>
          {STATUSES.map((st) => (
            <option key={st} value={st}>
              {st}
            </option>
          ))}
        </select>

        <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <input
            type="checkbox"
            checked={unverifiedOnly}
            onChange={(e) => setUnverifiedOnly(e.target.checked)}
          />
          <span>Unverified only</span>
        </label>

        <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <input
            type="checkbox"
            checked={blockedOnly}
            onChange={(e) => setBlockedOnly(e.target.checked)}
          />
          <span>Blocked only</span>
        </label>

        <div style={{ display: "inline-flex", gap: "6px", marginLeft: "auto" }}>
          <button
            type="button"
            className={`btn btn-sm ${activeTab === "list" ? "btn-primary" : ""}`}
            onClick={() => setActiveTab("list")}
          >
            Requirements &amp; Inspector
          </button>
          <button
            type="button"
            className={`btn btn-sm ${activeTab === "matrix" ? "btn-primary" : ""}`}
            onClick={() => setActiveTab("matrix")}
          >
            Traceability Matrix
          </button>
        </div>
      </div>

      {loading && (
        <StatePanel
          variant="loading"
          title="Loading requirements"
          message="Fetching authoritative requirements and traceability links from Control Plane."
        />
      )}

      {!loading && error && (
        <StatePanel
          variant="error"
          title="Unable to load requirements"
          message={error}
          actionLabel="Retry"
          onAction={() => void loadRequirements()}
        />
      )}

      {!loading && !error && requirements.length === 0 && (
        <StatePanel
          variant="empty"
          title="No matching requirements"
          message="No requirements match the current filters for this project."
        />
      )}

      {!loading && !error && requirements.length > 0 && activeTab === "list" && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "minmax(320px, 1.2fr) minmax(320px, 1fr)",
            gap: "16px",
            alignItems: "start",
          }}
        >
          {/* Requirement list */}
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            {requirements.map((req) => {
              const isSelected = req.id === selectedId;
              return (
                <button
                  key={req.id}
                  type="button"
                  onClick={() => {
                    setSelectedId(req.id);
                    setImpactReport(null);
                  }}
                  style={{
                    textAlign: "left",
                    padding: "12px",
                    borderRadius: "8px",
                    border: isSelected
                      ? "1px solid var(--accent)"
                      : "1px solid var(--border-subtle)",
                    background: isSelected
                      ? "var(--bg-elevated)"
                      : "var(--bg-surface)",
                    color: "var(--text-primary)",
                    cursor: "pointer",
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: "8px",
                    }}
                  >
                    <span className="mono" style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                      {req.id} · {req.category} · {req.priority.toUpperCase()}
                    </span>
                    <StatusBadge status={req.ui_status} />
                  </div>
                  <div style={{ fontWeight: 600, marginTop: "4px" }}>{req.title}</div>
                  {req.blocked_reason && (
                    <div
                      style={{
                        fontSize: "12px",
                        color: "var(--rose)",
                        marginTop: "4px",
                      }}
                    >
                      Blocked: {req.blocked_reason}
                    </div>
                  )}
                </button>
              );
            })}
          </div>

          {/* Requirement detail inspector */}
          {selectedRequirement && (
            <aside
              className="card"
              aria-label="Requirement detail inspector"
              style={{ display: "flex", flexDirection: "column", gap: "12px" }}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "8px",
                }}
              >
                <div>
                  <div className="mono" style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                    {selectedRequirement.id} · rev {selectedRequirement.revision}
                  </div>
                  <h3 style={{ margin: "4px 0 0" }}>{selectedRequirement.title}</h3>
                </div>
                <StatusBadge status={selectedRequirement.ui_status} />
              </div>

              {selectedRequirement.description && (
                <p style={{ margin: 0, color: "var(--text-secondary)" }}>
                  {selectedRequirement.description}
                </p>
              )}

              {selectedRequirement.rationale && (
                <div>
                  <strong style={{ fontSize: "12px" }}>Rationale</strong>
                  <p style={{ margin: "4px 0 0", color: "var(--text-secondary)" }}>
                    {selectedRequirement.rationale}
                  </p>
                </div>
              )}

              {/* Verification blockers (truthful state) */}
              {selectedMatrixRow && !selectedMatrixRow.can_verify && (
                <div
                  role="status"
                  style={{
                    padding: "10px 12px",
                    borderRadius: "8px",
                    border: "1px solid var(--border-subtle)",
                    background: "var(--bg-elevated)",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: "6px", fontWeight: 600 }}>
                    <AlertTriangle size={14} aria-hidden={true} />
                    <span>Not Verified — Missing Verification Evidence</span>
                  </div>
                  <ul style={{ margin: "6px 0 0 18px", padding: 0, fontSize: "12px" }}>
                    {selectedMatrixRow.verification_blockers.map((b, idx) => (
                      <li key={idx}>{b}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* Acceptance criteria */}
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: "6px", fontWeight: 600 }}>
                  <ShieldCheck size={14} aria-hidden={true} />
                  <span>
                    Acceptance Criteria ({selectedRequirement.acceptance_criteria.length})
                  </span>
                </div>
                {selectedRequirement.acceptance_criteria.length === 0 ? (
                  <p style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                    No acceptance criteria defined yet.
                  </p>
                ) : (
                  <ul style={{ margin: "6px 0 0", paddingLeft: "18px", fontSize: "12px" }}>
                    {selectedRequirement.acceptance_criteria.map((ac) => (
                      <li key={ac.id}>
                        <span className="mono">{ac.id}</span> [{ac.status}]: {ac.description}
                        {ac.evidence_ids.length > 0 && (
                          <span className="mono" style={{ color: "var(--text-muted)" }}>
                            {" "}
                            (evidence: {ac.evidence_ids.join(", ")})
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              {/* Traceability links */}
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: "6px", fontWeight: 600 }}>
                  <Link2 size={14} aria-hidden={true} />
                  <span>Traceability Chain</span>
                </div>
                <div className="mono" style={{ fontSize: "12px", marginTop: "6px", color: "var(--text-secondary)" }}>
                  <div>Blueprint: {selectedRequirement.links.blueprint_node_ids.join(", ") || "none"}</div>
                  <div>Design: {selectedRequirement.links.design_decision_ids.join(", ") || "none"}</div>
                  <div>Code: {selectedRequirement.links.code_change_refs.join(", ") || "none"}</div>
                  <div>Tests: {selectedRequirement.links.test_refs.join(", ") || "none"}</div>
                  <div>Evidence: {selectedRequirement.links.evidence_ids.join(", ") || "none"}</div>
                </div>
              </div>

              {/* Change-impact trigger & report */}
              <div>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={impactLoading}
                  onClick={() => void handleAnalyzeImpact(selectedRequirement.id)}
                >
                  <GitBranch size={13} aria-hidden={true} />{" "}
                  {impactLoading ? "Analyzing impact..." : "Analyze Change Impact"}
                </button>

                {impactReport && impactReport.requirement_id === selectedRequirement.id && (
                  <div
                    style={{
                      marginTop: "10px",
                      padding: "10px 12px",
                      borderRadius: "8px",
                      border: "1px solid var(--border-subtle)",
                      background: "var(--bg-elevated)",
                      fontSize: "12px",
                    }}
                  >
                    <div style={{ fontWeight: 600 }}>
                      Impact Severity: {impactReport.severity.toUpperCase()}
                      {impactReport.requires_reverification ? " · Re-verification Required" : ""}
                    </div>
                    <div className="mono" style={{ marginTop: "4px" }}>
                      Direct dependents: {impactReport.direct_dependent_requirement_ids.join(", ") || "none"}
                    </div>
                    <div className="mono">
                      Transitive dependents: {impactReport.transitive_dependent_requirement_ids.join(", ") || "none"}
                    </div>
                    <div className="mono">
                      Stale evidence: {impactReport.stale_evidence_ids.join(", ") || "none"}
                    </div>
                    <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
                      {impactReport.recommended_actions.map((act, idx) => (
                        <li key={idx}>{act}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              {/* Change history */}
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: "6px", fontWeight: 600 }}>
                  <History size={14} aria-hidden={true} />
                  <span>Change History ({selectedRequirement.change_history.length})</span>
                </div>
                <ul style={{ margin: "6px 0 0", paddingLeft: "18px", fontSize: "12px", color: "var(--text-secondary)" }}>
                  {selectedRequirement.change_history.map((ev) => (
                    <li key={ev.event_id}>
                      rev {ev.revision} · {ev.actor}: {ev.summary}
                    </li>
                  ))}
                </ul>
              </div>
            </aside>
          )}
        </div>
      )}

      {/* Traceability Matrix tab */}
      {!loading && !error && matrix.length > 0 && activeTab === "matrix" && (
        <div className="card" style={{ overflowX: "auto" }}>
          <table className="table" style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th>Requirement</th>
                <th>Status</th>
                <th>Design / Blueprint</th>
                <th>Code</th>
                <th>Tests</th>
                <th>Evidence</th>
                <th>Acceptance</th>
                <th>Gaps</th>
              </tr>
            </thead>
            <tbody>
              {matrix.map((row) => (
                <tr key={row.requirement_id}>
                  <td>
                    <div className="mono" style={{ fontSize: "12px" }}>{row.requirement_id}</div>
                    <div>{row.title}</div>
                  </td>
                  <td>
                    <StatusBadge status={row.ui_status} />
                  </td>
                  <td className="mono">
                    {row.design_links_count + row.blueprint_nodes_count}
                  </td>
                  <td className="mono">{row.code_refs_count}</td>
                  <td className="mono">{row.test_refs_count}</td>
                  <td className="mono">{row.evidence_count}</td>
                  <td className="mono">
                    {row.acceptance_passed}/{row.acceptance_total}
                  </td>
                  <td className="mono" style={{ fontSize: "12px" }}>
                    {row.traceability_gaps.length === 0
                      ? "complete"
                      : row.traceability_gaps.join(", ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
};
