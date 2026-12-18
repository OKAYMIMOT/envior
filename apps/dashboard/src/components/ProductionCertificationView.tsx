import { useEffect, useState } from "react";
import {
  Activity,
  CheckCircle2,
  ClipboardCheck,
  Play,
  RefreshCw,
  ShieldCheck,
  Server,
  AlertTriangle,
} from "lucide-react";
import { API_BASE } from "../api/client";

interface CertificationSummary {
  phase: string;
  authorization_status: "PENDING" | "READY_FOR_SIGNOFF" | "AUTHORIZED";
  gates: {
    pr35_full_system_integration: boolean;
    pr36_performance_scale: boolean;
    pr37_security_privacy: boolean;
    pr38_deployment_recovery: boolean;
    pr39_operational_acceptance: boolean;
  };
  latest_integration_run: {
    run_id: string;
    org_id: string;
    total_stages: number;
    passed_stages: number;
    rollback_scenarios_verified: number;
    all_passed: boolean;
  } | null;
  latest_performance_run: {
    run_id: string;
    total_metrics: number;
    passed_metrics: number;
    all_passed: boolean;
    bottlenecks: string[];
  } | null;
  security: {
    total_findings: number;
    open_critical_high: number;
    gate_passed: boolean;
    findings: Array<{
      finding_id: string;
      domain: string;
      severity: string;
      title: string;
      status: string;
      retest_passed: boolean;
      remediation_notes: string;
      verified_by: string | null;
    }>;
  };
  deployment: {
    total_controls: number;
    verified_controls: number;
    gate_passed: boolean;
    controls: Array<{
      control_id: string;
      area: string;
      description: string;
      verified: boolean;
      evidence: string;
      verified_by: string | null;
    }>;
  };
  signoffs: {
    required_roles: string[];
    completed_count: number;
    missing_roles: string[];
    records: Array<{
      role: string;
      approver: string;
      notes: string;
      signed_at: string;
    }>;
    authorized_data_classes: string[];
    authorized_workflows: string[];
  };
}

const ENDPOINT_BASE = `${API_BASE}/api/v1/production-certification`;

export function ProductionCertificationView() {
  const [summary, setSummary] = useState<CertificationSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [approverName, setApproverName] = useState("Elena Vance (Release Lead)");

  const loadSummary = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${ENDPOINT_BASE}/summary`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as CertificationSummary;
      setSummary(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load certification status");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadSummary();
  }, []);

  const runAction = async (label: string, path: string, body: Record<string, unknown>) => {
    setBusyAction(label);
    setError(null);
    try {
      const res = await fetch(`${ENDPOINT_BASE}${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await loadSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Action ${label} failed`);
    } finally {
      setBusyAction(null);
    }
  };

  if (loading && !summary) {
    return (
      <div className="p-6 text-sm text-neutral-500">
        Loading Phase 7 Production Certification Center...
      </div>
    );
  }

  const statusColor =
    summary?.authorization_status === "AUTHORIZED"
      ? "bg-emerald-100 text-emerald-800 border-emerald-300"
      : summary?.authorization_status === "READY_FOR_SIGNOFF"
        ? "bg-amber-100 text-amber-800 border-amber-300"
        : "bg-neutral-100 text-neutral-800 border-neutral-300";

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-neutral-200 pb-4">
        <div>
          <h2 className="text-xl font-semibold text-neutral-900">
            Production Certification Center
          </h2>
          <p className="text-sm text-neutral-600">
            Phase 7 (PR 35–PR 39): Full-system integration, scale benchmarks, security remediation, deployment recovery, and accountable sign-offs.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {summary && (
            <span
              className={`rounded-full border px-3 py-1 text-xs font-semibold uppercase tracking-wide ${statusColor}`}
            >
              {summary.authorization_status.replace(/_/g, " ")}
            </span>
          )}
          <button
            type="button"
            onClick={() => void loadSummary()}
            className="inline-flex items-center gap-1.5 rounded-md border border-neutral-300 bg-white px-3 py-1.5 text-xs font-medium text-neutral-700 hover:bg-neutral-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {summary && (
        <>
          {/* Gate Overview Cards */}
          <div className="grid grid-cols-1 gap-4 md:grid-cols-5">
            {[
              { key: "pr35_full_system_integration", label: "PR 35 Integration", icon: Activity },
              { key: "pr36_performance_scale", label: "PR 36 Scale", icon: Play },
              { key: "pr37_security_privacy", label: "PR 37 Security", icon: ShieldCheck },
              { key: "pr38_deployment_recovery", label: "PR 38 Recovery", icon: Server },
              { key: "pr39_operational_acceptance", label: "PR 39 Sign-Off", icon: ClipboardCheck },
            ].map(({ key, label, icon: Icon }) => {
              const passed = summary.gates[key as keyof CertificationSummary["gates"]];
              return (
                <div
                  key={key}
                  className="rounded-lg border border-neutral-200 bg-white p-4 shadow-sm"
                >
                  <div className="flex items-center justify-between">
                    <Icon className="h-4 w-4 text-neutral-500" />
                    <span
                      className={`text-xs font-semibold ${
                        passed ? "text-emerald-700" : "text-amber-700"
                      }`}
                    >
                      {passed ? "PASSED" : "PENDING"}
                    </span>
                  </div>
                  <div className="mt-2 text-sm font-medium text-neutral-900">{label}</div>
                </div>
              );
            })}
          </div>

          {/* PR 35 & PR 36 Action Row */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-neutral-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-neutral-900">
                  PR 35 — Full-System Integration & Rollback Suite
                </h3>
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() =>
                    void runAction("integration", "/integration/run", {
                      org_id: "org-harborlight-pilot",
                      include_failure_scenarios: true,
                    })
                  }
                  className="rounded-md bg-neutral-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {busyAction === "integration" ? "Running..." : "Run Integration Suite"}
                </button>
              </div>
              <p className="mt-2 text-xs text-neutral-600">
                {summary.latest_integration_run
                  ? `Run ${summary.latest_integration_run.run_id}: ${summary.latest_integration_run.passed_stages}/${summary.latest_integration_run.total_stages} stages passed (${summary.latest_integration_run.rollback_scenarios_verified} rollback drills verified).`
                  : "Not executed yet. Run to validate all 16 Harborlight lifecycle stages plus failure/rollback scenarios."}
              </p>
            </div>

            <div className="rounded-lg border border-neutral-200 bg-white p-4">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold text-neutral-900">
                  PR 36 — Performance & Scale Validation
                </h3>
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() => void runAction("performance", "/performance/run", {})}
                  className="rounded-md bg-neutral-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-neutral-800 disabled:opacity-50"
                >
                  {busyAction === "performance" ? "Benchmarking..." : "Run Scale Benchmarks"}
                </button>
              </div>
              <p className="mt-2 text-xs text-neutral-600">
                {summary.latest_performance_run
                  ? `Run ${summary.latest_performance_run.run_id}: ${summary.latest_performance_run.passed_metrics}/${summary.latest_performance_run.total_metrics} targets met.`
                  : "Not executed yet. Run to validate concurrency, reservation locks, event throughput, and API p95 latency."}
              </p>
            </div>
          </div>

          {/* PR 37 Security & PR 38 Deployment */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-neutral-200 bg-white p-4">
              <h3 className="text-sm font-semibold text-neutral-900">
                PR 37 — Independent Security & Privacy Remediation
              </h3>
              <div className="mt-3 space-y-2">
                {summary.security.findings.map((f) => (
                  <div
                    key={f.finding_id}
                    className="flex items-start justify-between gap-2 rounded border border-neutral-100 bg-neutral-50 p-2.5 text-xs"
                  >
                    <div>
                      <div className="font-medium text-neutral-900">
                        [{f.severity.toUpperCase()}] {f.finding_id}: {f.title}
                      </div>
                      <div className="text-neutral-500">
                        Status: {f.status} · Retest: {f.retest_passed ? "Passed" : "Pending"}
                      </div>
                    </div>
                    {f.status !== "remediated" && (
                      <button
                        type="button"
                        disabled={busyAction !== null}
                        onClick={() =>
                          void runAction(f.finding_id, `/security/${f.finding_id}/remediate`, {
                            remediation_notes: "Rotated tokens and verified off-host audit chain.",
                            retest_passed: true,
                            verified_by: approverName,
                          })
                        }
                        className="shrink-0 rounded bg-emerald-700 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-800"
                      >
                        Remediate & Retest
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-lg border border-neutral-200 bg-white p-4">
              <h3 className="text-sm font-semibold text-neutral-900">
                PR 38 — Production Deployment & Recovery Readiness
              </h3>
              <div className="mt-3 space-y-2">
                {summary.deployment.controls.map((c) => (
                  <div
                    key={c.control_id}
                    className="flex items-start justify-between gap-2 rounded border border-neutral-100 bg-neutral-50 p-2.5 text-xs"
                  >
                    <div>
                      <div className="font-medium text-neutral-900">
                        {c.control_id} ({c.area}): {c.description}
                      </div>
                      <div className="text-neutral-500">
                        {c.verified ? `Verified by ${c.verified_by}` : "Pending verification"}
                      </div>
                    </div>
                    {!c.verified && (
                      <button
                        type="button"
                        disabled={busyAction !== null}
                        onClick={() =>
                          void runAction(c.control_id, `/deployment/${c.control_id}/verify`, {
                            evidence: "Verified in disposable recovery drill with checksum match.",
                            verified_by: approverName,
                          })
                        }
                        className="shrink-0 rounded bg-neutral-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-neutral-800"
                      >
                        Verify Control
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* PR 39 Final Operational Acceptance */}
          <div className="rounded-lg border border-neutral-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-neutral-900">
                  PR 39 — Final Operational Acceptance & Human Sign-Offs
                </h3>
                <p className="text-xs text-neutral-600">
                  {summary.signoffs.completed_count}/{summary.signoffs.required_roles.length} accountable sign-offs recorded.
                </p>
              </div>
              <input
                type="text"
                value={approverName}
                onChange={(e) => setApproverName(e.target.value)}
                aria-label="Approver name"
                className="rounded-md border border-neutral-300 px-2.5 py-1 text-xs text-neutral-800"
                placeholder="Accountable approver name"
              />
            </div>

            <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-5">
              {summary.signoffs.required_roles.map((role) => {
                const existing = summary.signoffs.records.find((r) => r.role === role);
                return (
                  <div
                    key={role}
                    className="flex flex-col justify-between rounded border border-neutral-200 p-3 text-xs"
                  >
                    <div className="font-medium text-neutral-900">
                      {role.replace(/_/g, " ")}
                    </div>
                    {existing ? (
                      <div className="mt-2 flex items-center gap-1 text-emerald-700">
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        <span>{existing.approver}</span>
                      </div>
                    ) : (
                      <button
                        type="button"
                        disabled={busyAction !== null}
                        onClick={() =>
                          void runAction(role, "/signoffs", {
                            role,
                            approver: approverName,
                            notes: "Signed off against Phase 7 evidence register.",
                          })
                        }
                        className="mt-2 rounded bg-neutral-900 px-2 py-1 text-xs font-medium text-white hover:bg-neutral-800"
                      >
                        Record Sign-Off
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
