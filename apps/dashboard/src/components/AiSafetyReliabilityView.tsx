import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, RefreshCw, Shield, XCircle } from "lucide-react";
import { API_BASE } from "../api/client";

interface AiSafetySummary {
  pr_code: string;
  title: string;
  allowed_ai_actions: string[];
  sensitive_decision_domains: string[];
  authorized_approver_roles: string[];
  metrics: {
    total_evaluations: number;
    pending_human_approvals: number;
    approved_decisions: number;
    rejected_decisions: number;
    deterministic_fallbacks: number;
    validation_failures: number;
    blocked_autonomous_decisions: number;
    provenance_records: number;
  };
}

interface AiEvaluationRecord {
  evaluation_id: string;
  organization_id: string;
  action_type: string;
  domain: string;
  is_sensitive_decision: boolean;
  status: string;
  structured_output: Record<string, unknown>;
  validation_errors: string[];
  fallback_used: boolean;
  fallback_reason: string | null;
  provenance_id: string;
  human_approver_id: string | null;
  human_approver_role: string | null;
  human_decision_reason: string | null;
  decided_at: string | null;
  created_at: string;
}

interface ProvenanceRecord {
  provenance_id: string;
  evaluation_id: string;
  organization_id: string;
  action_type: string;
  provider: string;
  model_id: string;
  model_version: string;
  prompt_hash: string;
  latency_ms: number;
  fallback_used: boolean;
  validation_passed: boolean;
  created_at: string;
}

export function AiSafetyReliabilityView() {
  const [summary, setSummary] = useState<AiSafetySummary | null>(null);
  const [evaluations, setEvaluations] = useState<AiEvaluationRecord[]>([]);
  const [provenance, setProvenance] = useState<ProvenanceRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Simulator form state
  const [actionType, setActionType] = useState("recommend");
  const [domain, setDomain] = useState("allocation");
  const [inputText, setInputText] = useState(
    "Recommend allocating 10 hygiene kits to Harbor Shelter intake #204"
  );
  const [simulateProviderFailure, setSimulateProviderFailure] = useState(false);
  const [approverId, setApproverId] = useState("ops-lead-1");
  const [approverRole, setApproverRole] = useState("ops_manager");
  const [actionMessage, setActionMessage] = useState<string | null>(null);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [sumRes, evalRes, provRes] = await Promise.all([
        fetch(`${API_BASE}/api/v1/ai-safety/summary`),
        fetch(`${API_BASE}/api/v1/ai-safety/evaluations`),
        fetch(`${API_BASE}/api/v1/ai-safety/provenance`),
      ]);
      if (!sumRes.ok || !evalRes.ok || !provRes.ok) {
        throw new Error("Failed to load AI Safety & Reliability telemetry.");
      }
      setSummary(await sumRes.json());
      setEvaluations(await evalRes.json());
      setProvenance(await provRes.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const handleRunEvaluation = async () => {
    setActionMessage(null);
    setError(null);
    const rawOutput: Record<string, unknown> = {
      summary: `AI ${actionType} output for ${domain}`,
      confidence: 0.91,
    };
    if (actionType === "classify") rawOutput.category = "urgent_supplies";
    if (actionType === "extract") rawOutput.items = [{ name: "hygiene kit", qty: 10 }];
    if (actionType === "recommend") rawOutput.recommendation = "route_to_harbor_shelter";
    if (actionType === "forecast") rawOutput.projected_value = 42;

    try {
      const res = await fetch(`${API_BASE}/api/v1/ai-safety/evaluate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          organization_id: "org-harborlight-pilot",
          action_type: actionType,
          domain,
          input_text: inputText,
          provider: "ollama-local",
          model_id: "qwen2.5-coder:14b",
          model_version: "2026.1",
          raw_output: rawOutput,
          provider_failed: simulateProviderFailure,
          latency_ms: 120,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Evaluation rejected by AI safety policy.");
      }
      setActionMessage(
        `Recorded ${data.evaluation_id} (${data.status})${
          data.fallback_used ? " via deterministic fallback" : ""
        }.`
      );
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation failed");
    }
  };

  const handleDecision = async (evaluationId: string, decision: "APPROVED" | "REJECTED") => {
    setActionMessage(null);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/ai-safety/evaluations/${evaluationId}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approver_id: approverId,
          approver_role: approverRole,
          actor_type: "human",
          decision,
          reason: `${decision} via AI Safety & Reliability Console`,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Approval action rejected.");
      }
      setActionMessage(`Evaluation ${evaluationId} marked ${data.status} by ${approverId}.`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
    }
  };

  return (
    <div style={{ padding: "20px", display: "flex", flexDirection: "column", gap: "18px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <div>
          <h2 style={{ margin: 0, display: "flex", alignItems: "center", gap: "8px" }}>
            <Shield size={20} /> AI Safety &amp; Reliability (PR 1.17)
          </h2>
          <p style={{ margin: "4px 0 0", opacity: 0.75, fontSize: "13px" }}>
            Structured output validation, model provenance, deterministic fallbacks, and mandatory
            human approval for sensitive eligibility, acceptance, allocation, and distribution
            decisions.
          </p>
        </div>
        <button onClick={() => void loadData()} disabled={loading}>
          <RefreshCw size={14} /> Refresh
        </button>
      </div>

      {error && (
        <div
          style={{
            padding: "10px 14px",
            borderRadius: "8px",
            background: "rgba(220, 38, 38, 0.12)",
            border: "1px solid rgba(220, 38, 38, 0.35)",
            fontSize: "13px",
          }}
        >
          {error}
        </div>
      )}

      {actionMessage && (
        <div
          style={{
            padding: "10px 14px",
            borderRadius: "8px",
            background: "rgba(22, 163, 74, 0.12)",
            border: "1px solid rgba(22, 163, 74, 0.35)",
            fontSize: "13px",
          }}
        >
          {actionMessage}
        </div>
      )}

      {summary && (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
            gap: "12px",
          }}
        >
          <div className="card" style={{ padding: "14px" }}>
            <div style={{ fontSize: "12px", opacity: 0.7 }}>Total Evaluations</div>
            <div style={{ fontSize: "24px", fontWeight: 700 }}>
              {summary.metrics.total_evaluations}
            </div>
          </div>
          <div className="card" style={{ padding: "14px" }}>
            <div style={{ fontSize: "12px", opacity: 0.7 }}>Pending Human Approvals</div>
            <div style={{ fontSize: "24px", fontWeight: 700 }}>
              {summary.metrics.pending_human_approvals}
            </div>
          </div>
          <div className="card" style={{ padding: "14px" }}>
            <div style={{ fontSize: "12px", opacity: 0.7 }}>Deterministic Fallbacks</div>
            <div style={{ fontSize: "24px", fontWeight: 700 }}>
              {summary.metrics.deterministic_fallbacks}
            </div>
          </div>
          <div className="card" style={{ padding: "14px" }}>
            <div style={{ fontSize: "12px", opacity: 0.7 }}>Blocked Autonomous Decisions</div>
            <div style={{ fontSize: "24px", fontWeight: 700 }}>
              {summary.metrics.blocked_autonomous_decisions}
            </div>
          </div>
        </div>
      )}

      <div className="card" style={{ padding: "16px", display: "flex", flexDirection: "column", gap: "10px" }}>
        <h3 style={{ margin: 0, fontSize: "15px" }}>Evaluate AI Action</h3>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "10px", alignItems: "center" }}>
          <select value={actionType} onChange={(e) => setActionType(e.target.value)}>
            <option value="classify">classify</option>
            <option value="extract">extract</option>
            <option value="summarize">summarize</option>
            <option value="forecast">forecast</option>
            <option value="recommend">recommend</option>
          </select>
          <select value={domain} onChange={(e) => setDomain(e.target.value)}>
            <option value="donation_intake">donation_intake (standard)</option>
            <option value="eligibility">eligibility (sensitive)</option>
            <option value="acceptance">acceptance (sensitive)</option>
            <option value="allocation">allocation (sensitive)</option>
            <option value="distribution">distribution (sensitive)</option>
          </select>
          <label style={{ display: "flex", alignItems: "center", gap: "6px", fontSize: "13px" }}>
            <input
              type="checkbox"
              checked={simulateProviderFailure}
              onChange={(e) => setSimulateProviderFailure(e.target.checked)}
            />
            Simulate provider failure (test fallback)
          </label>
          <button onClick={() => void handleRunEvaluation()}>Run Governed Evaluation</button>
        </div>
        <input
          type="text"
          value={inputText}
          onChange={(e) => setInputText(e.target.value)}
          placeholder="Input text for AI evaluation..."
          style={{ width: "100%", padding: "8px" }}
        />
      </div>

      <div className="card" style={{ padding: "16px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" }}>
          <h3 style={{ margin: 0, fontSize: "15px" }}>Evaluations &amp; Human Approval Queue</h3>
          <div style={{ display: "flex", gap: "8px", alignItems: "center", fontSize: "12px" }}>
            <span>Approver:</span>
            <input
              value={approverId}
              onChange={(e) => setApproverId(e.target.value)}
              style={{ width: "110px", padding: "4px 6px" }}
            />
            <select value={approverRole} onChange={(e) => setApproverRole(e.target.value)}>
              <option value="ops_manager">ops_manager</option>
              <option value="admin">admin</option>
              <option value="case_supervisor">case_supervisor</option>
              <option value="compliance_officer">compliance_officer</option>
            </select>
          </div>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
          {evaluations.map((ev) => (
            <div
              key={ev.evaluation_id}
              style={{
                padding: "12px",
                borderRadius: "8px",
                border: "1px solid rgba(128,128,128,0.25)",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: "12px",
              }}
            >
              <div>
                <div style={{ fontWeight: 600, fontSize: "13px" }}>
                  {ev.evaluation_id} · {ev.action_type} ({ev.domain}) ·{" "}
                  <span>{ev.status}</span>
                  {ev.fallback_used && (
                    <span style={{ marginLeft: "8px", color: "#d97706" }}>
                      <AlertTriangle size={12} /> Deterministic Fallback
                    </span>
                  )}
                </div>
                <div style={{ fontSize: "12px", opacity: 0.8, marginTop: "4px" }}>
                  {String(ev.structured_output?.summary ?? "")}
                </div>
                {ev.human_approver_id && (
                  <div style={{ fontSize: "11px", opacity: 0.7, marginTop: "2px" }}>
                    Decided by {ev.human_approver_id} ({ev.human_approver_role})
                  </div>
                )}
              </div>
              {ev.status === "PENDING_HUMAN_APPROVAL" && (
                <div style={{ display: "flex", gap: "6px" }}>
                  <button onClick={() => void handleDecision(ev.evaluation_id, "APPROVED")}>
                    <CheckCircle2 size={14} /> Approve
                  </button>
                  <button onClick={() => void handleDecision(ev.evaluation_id, "REJECTED")}>
                    <XCircle size={14} /> Reject
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      <div className="card" style={{ padding: "16px" }}>
        <h3 style={{ margin: "0 0 10px", fontSize: "15px" }}>Model &amp; Provider Provenance</h3>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "12px" }}>
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "1px solid rgba(128,128,128,0.25)" }}>
                <th style={{ padding: "6px" }}>Provenance ID</th>
                <th style={{ padding: "6px" }}>Evaluation</th>
                <th style={{ padding: "6px" }}>Provider / Model</th>
                <th style={{ padding: "6px" }}>Prompt Hash</th>
                <th style={{ padding: "6px" }}>Validated</th>
                <th style={{ padding: "6px" }}>Fallback</th>
              </tr>
            </thead>
            <tbody>
              {provenance.slice(0, 15).map((p) => (
                <tr key={p.provenance_id} style={{ borderBottom: "1px solid rgba(128,128,128,0.12)" }}>
                  <td style={{ padding: "6px" }}>{p.provenance_id}</td>
                  <td style={{ padding: "6px" }}>{p.evaluation_id}</td>
                  <td style={{ padding: "6px" }}>
                    {p.provider} / {p.model_id} ({p.model_version})
                  </td>
                  <td style={{ padding: "6px", fontFamily: "monospace" }}>{p.prompt_hash}</td>
                  <td style={{ padding: "6px" }}>{p.validation_passed ? "Yes" : "No"}</td>
                  <td style={{ padding: "6px" }}>{p.fallback_used ? "Yes" : "No"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
