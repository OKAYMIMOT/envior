import { useEffect, useState } from "react";
import { CheckCircle2, Layers, ShieldAlert, ShieldCheck } from "lucide-react";

interface PreservationSummary {
  pr_code: string;
  title: string;
  total_evaluations: number;
  passed_evaluations: number;
  requires_compat_layer: number;
  blocked_rewrite_risks: number;
  pass_rate: number;
  active_compatibility_layers: number;
  total_compatibility_layers: number;
  principles: string[];
}

interface PreservationEvaluation {
  evaluation_id: string;
  proposal_title: string;
  verdict: "PRESERVE_PASS" | "REQUIRES_COMPAT_LAYER" | "BLOCKED_REWRITE_RISK";
  rewrite_ratio: number;
  violations: Array<{
    code: string;
    severity: string;
    rule: string;
    message: string;
    remediation: string;
  }>;
  recommendations: string[];
  created_at: string;
}

interface CompatibilityLayer {
  layer_id: string;
  name: string;
  legacy_contract: string;
  target_contract: string;
  migration_id: string | null;
  sunset_policy: string;
  status: "active" | "retired";
  created_at: string;
  retired_at: string | null;
}

const API_BASE =
  (import.meta as unknown as { env?: Record<string, string> }).env
    ?.VITE_API_BASE_URL || "";

export function PreserveBeforeReplacingView() {
  const [summary, setSummary] = useState<PreservationSummary | null>(null);
  const [evaluations, setEvaluations] = useState<PreservationEvaluation[]>([]);
  const [layers, setLayers] = useState<CompatibilityLayer[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [proposalTitle, setProposalTitle] = useState(
    "Incremental intake payload v2 adapter"
  );
  const [filesModified, setFilesModified] = useState(2);
  const [filesDeleted, setFilesDeleted] = useState(0);
  const [totalModuleFiles, setTotalModuleFiles] = useState(10);
  const [removedEndpoints, setRemovedEndpoints] = useState("");
  const [dbOperations, setDbOperations] = useState("");
  const [hasCompatLayer, setHasCompatLayer] = useState(true);
  const [hasPlannedMigration, setHasPlannedMigration] = useState(false);

  const loadData = async () => {
    try {
      setLoading(true);
      setError(null);
      const [sumRes, evalRes, layerRes] = await Promise.all([
        fetch(`${API_BASE}/api/v1/preservation/summary`),
        fetch(`${API_BASE}/api/v1/preservation/evaluations`),
        fetch(`${API_BASE}/api/v1/preservation/compatibility-layers`),
      ]);
      if (!sumRes.ok || !evalRes.ok || !layerRes.ok) {
        throw new Error("Failed to load preservation governance telemetry");
      }
      setSummary(await sumRes.json());
      const evalJson = await evalRes.json();
      setEvaluations(evalJson.evaluations || []);
      const layerJson = await layerRes.json();
      setLayers(layerJson.compatibility_layers || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const handleEvaluate = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setError(null);
      const res = await fetch(`${API_BASE}/api/v1/preservation/evaluate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          proposal_title: proposalTitle,
          files_modified: Number(filesModified),
          files_deleted: Number(filesDeleted),
          total_module_files: Number(totalModuleFiles),
          removed_endpoints: removedEndpoints
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          db_operations: dbOperations
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          has_compatibility_layer: hasCompatLayer,
          has_planned_migration: hasPlannedMigration,
        }),
      });
      if (!res.ok) {
        throw new Error("Evaluation request failed");
      }
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed");
    }
  };

  const handleRetireLayer = async (layerId: string) => {
    try {
      setError(null);
      const res = await fetch(
        `${API_BASE}/api/v1/preservation/compatibility-layers/${layerId}/retire`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ migration_verified: true }),
        }
      );
      if (!res.ok) {
        throw new Error("Failed to retire compatibility layer");
      }
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Retirement failed");
    }
  };

  return (
    <div style={{ padding: "24px", display: "flex", flexDirection: "column", gap: "20px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0, fontSize: "20px", fontWeight: 700 }}>
            PR 1.9 — Preserve Before Replacing
          </h2>
          <p style={{ margin: "4px 0 0", opacity: 0.75, fontSize: "13px" }}>
            Incremental refactoring guard, API &amp; DB contract preservation, and compatibility-layer registry.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadData()}
          style={{
            padding: "8px 14px",
            borderRadius: "8px",
            border: "1px solid var(--border, #2e2925)",
            background: "var(--surface, #1b1917)",
            color: "inherit",
            cursor: "pointer",
            fontSize: "13px",
            fontWeight: 600,
          }}
        >
          Refresh
        </button>
      </div>

      {error && (
        <div
          style={{
            padding: "12px 14px",
            borderRadius: "8px",
            border: "1px solid #9b2c2c",
            background: "rgba(155, 44, 44, 0.12)",
            fontSize: "13px",
          }}
        >
          {error}
        </div>
      )}

      {loading && !summary ? (
        <div style={{ opacity: 0.7, fontSize: "13px" }}>Loading preservation governance...</div>
      ) : (
        <>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
              gap: "12px",
            }}
          >
            <div style={{ padding: "16px", borderRadius: "10px", border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12px", opacity: 0.75 }}>
                <ShieldCheck size={16} /> Pass Rate
              </div>
              <div style={{ fontSize: "24px", fontWeight: 700, marginTop: "6px" }}>
                {summary?.pass_rate ?? 100}%
              </div>
            </div>
            <div style={{ padding: "16px", borderRadius: "10px", border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12px", opacity: 0.75 }}>
                <CheckCircle2 size={16} /> Total Evaluations
              </div>
              <div style={{ fontSize: "24px", fontWeight: 700, marginTop: "6px" }}>
                {summary?.total_evaluations ?? 0}
              </div>
            </div>
            <div style={{ padding: "16px", borderRadius: "10px", border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12px", opacity: 0.75 }}>
                <Layers size={16} /> Active Compat Layers
              </div>
              <div style={{ fontSize: "24px", fontWeight: 700, marginTop: "6px" }}>
                {summary?.active_compatibility_layers ?? 0}
              </div>
            </div>
            <div style={{ padding: "16px", borderRadius: "10px", border: "1px solid var(--border, #2e2925)", background: "var(--surface, #1b1917)" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12px", opacity: 0.75 }}>
                <ShieldAlert size={16} /> Blocked Rewrite Risks
              </div>
              <div style={{ fontSize: "24px", fontWeight: 700, marginTop: "6px" }}>
                {summary?.blocked_rewrite_risks ?? 0}
              </div>
            </div>
          </div>

          <form
            onSubmit={handleEvaluate}
            style={{
              padding: "16px",
              borderRadius: "10px",
              border: "1px solid var(--border, #2e2925)",
              background: "var(--surface, #1b1917)",
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
              gap: "12px",
            }}
          >
            <div style={{ gridColumn: "1 / -1", fontWeight: 600, fontSize: "14px" }}>
              Evaluate Refactor / Migration Proposal
            </div>
            <label style={{ display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" }}>
              Proposal Title
              <input
                value={proposalTitle}
                onChange={(e) => setProposalTitle(e.target.value)}
                style={{ padding: "8px", borderRadius: "6px", border: "1px solid var(--border, #2e2925)", background: "transparent", color: "inherit" }}
              />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" }}>
              Files Modified / Deleted / Total
              <div style={{ display: "flex", gap: "6px" }}>
                <input
                  type="number"
                  min={0}
                  value={filesModified}
                  onChange={(e) => setFilesModified(Number(e.target.value))}
                  style={{ width: "33%", padding: "8px", borderRadius: "6px", border: "1px solid var(--border, #2e2925)", background: "transparent", color: "inherit" }}
                />
                <input
                  type="number"
                  min={0}
                  value={filesDeleted}
                  onChange={(e) => setFilesDeleted(Number(e.target.value))}
                  style={{ width: "33%", padding: "8px", borderRadius: "6px", border: "1px solid var(--border, #2e2925)", background: "transparent", color: "inherit" }}
                />
                <input
                  type="number"
                  min={1}
                  value={totalModuleFiles}
                  onChange={(e) => setTotalModuleFiles(Number(e.target.value))}
                  style={{ width: "33%", padding: "8px", borderRadius: "6px", border: "1px solid var(--border, #2e2925)", background: "transparent", color: "inherit" }}
                />
              </div>
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" }}>
              Removed Endpoints (comma-separated)
              <input
                value={removedEndpoints}
                onChange={(e) => setRemovedEndpoints(e.target.value)}
                placeholder="e.g. POST /api/v1/legacy"
                style={{ padding: "8px", borderRadius: "6px", border: "1px solid var(--border, #2e2925)", background: "transparent", color: "inherit" }}
              />
            </label>
            <label style={{ display: "flex", flexDirection: "column", gap: "4px", fontSize: "12px" }}>
              DB Operations (comma-separated)
              <input
                value={dbOperations}
                onChange={(e) => setDbOperations(e.target.value)}
                placeholder="e.g. DROP COLUMN old_col"
                style={{ padding: "8px", borderRadius: "6px", border: "1px solid var(--border, #2e2925)", background: "transparent", color: "inherit" }}
              />
            </label>
            <div style={{ display: "flex", gap: "16px", alignItems: "center", fontSize: "12px" }}>
              <label style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                <input
                  type="checkbox"
                  checked={hasCompatLayer}
                  onChange={(e) => setHasCompatLayer(e.target.checked)}
                />
                Has Compatibility Layer
              </label>
              <label style={{ display: "flex", gap: "6px", alignItems: "center" }}>
                <input
                  type="checkbox"
                  checked={hasPlannedMigration}
                  onChange={(e) => setHasPlannedMigration(e.target.checked)}
                />
                Has Planned Migration
              </label>
            </div>
            <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "flex-end" }}>
              <button
                type="submit"
                style={{
                  padding: "8px 16px",
                  borderRadius: "8px",
                  border: "none",
                  background: "#b07d56",
                  color: "#11100f",
                  fontWeight: 700,
                  cursor: "pointer",
                  fontSize: "13px",
                }}
              >
                Run Preservation Check
              </button>
            </div>
          </form>

          <div
            style={{
              padding: "16px",
              borderRadius: "10px",
              border: "1px solid var(--border, #2e2925)",
              background: "var(--surface, #1b1917)",
            }}
          >
            <h3 style={{ margin: "0 0 12px", fontSize: "14px" }}>
              Compatibility Layers &amp; Migrations ({layers.length})
            </h3>
            <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
              {layers.map((layer) => (
                <div
                  key={layer.layer_id}
                  style={{
                    padding: "12px",
                    borderRadius: "8px",
                    border: "1px solid var(--border, #2e2925)",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    gap: "12px",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 600, fontSize: "13px" }}>
                      {layer.name}{" "}
                      <span style={{ opacity: 0.7, fontWeight: 400 }}>
                        ({layer.status})
                      </span>
                    </div>
                    <div style={{ fontSize: "12px", opacity: 0.75, marginTop: "2px" }}>
                      {layer.legacy_contract} → {layer.target_contract}
                    </div>
                  </div>
                  {layer.status === "active" && (
                    <button
                      type="button"
                      onClick={() => void handleRetireLayer(layer.layer_id)}
                      style={{
                        padding: "6px 10px",
                        borderRadius: "6px",
                        border: "1px solid var(--border, #2e2925)",
                        background: "transparent",
                        color: "inherit",
                        cursor: "pointer",
                        fontSize: "12px",
                      }}
                    >
                      Retire (Verified)
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>

          <div
            style={{
              padding: "16px",
              borderRadius: "10px",
              border: "1px solid var(--border, #2e2925)",
              background: "var(--surface, #1b1917)",
            }}
          >
            <h3 style={{ margin: "0 0 12px", fontSize: "14px" }}>
              Recent Preservation Evaluations ({evaluations.length})
            </h3>
            {evaluations.length === 0 ? (
              <div style={{ fontSize: "13px", opacity: 0.7 }}>
                No proposals evaluated yet. Submit a proposal above to verify preservation rules.
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                {evaluations.map((ev) => (
                  <div
                    key={ev.evaluation_id}
                    style={{
                      padding: "12px",
                      borderRadius: "8px",
                      border: "1px solid var(--border, #2e2925)",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: "13px", fontWeight: 600 }}>
                      <span>{ev.proposal_title}</span>
                      <span>{ev.verdict}</span>
                    </div>
                    {ev.violations.length > 0 && (
                      <ul style={{ margin: "6px 0 0", paddingLeft: "18px", fontSize: "12px", opacity: 0.85 }}>
                        {ev.violations.map((v, idx) => (
                          <li key={`${ev.evaluation_id}-${idx}`}>
                            [{v.severity.toUpperCase()}] {v.code}: {v.message}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
