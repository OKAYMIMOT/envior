import React, { useEffect, useState } from "react";
import { API_BASE } from "../api/client";

interface AntiOptimismRule {
  rule_id: string;
  claim_domain: string;
  insufficient_proof: string;
  required_proof: string;
  principle: string;
  max_status_without_required_proof: string;
}

interface EvidenceRecord {
  record_id: string;
  feature: string;
  claim_domain: string;
  claimed_status: string;
  effective_status: string;
  downgraded: boolean;
  provided_proofs: string[];
  missing_proofs: string[];
  what_was_tested: string;
  where_it_ran: string;
  unverified_gaps: string[];
  violated_rule_ids: string[];
  recorded_by: string;
  recorded_at: string;
}

interface EvidenceSummary {
  principle: string;
  total_records: number;
  verified_or_ready_count: number;
  optimism_downgraded_count: number;
  total_unverified_gaps: number;
  status_counts: Record<string, number>;
  rules: AntiOptimismRule[];
  records: EvidenceRecord[];
}

export const EvidenceOverOptimismView: React.FC = () => {
  const [summary, setSummary] = useState<EvidenceSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [feature, setFeature] = useState("MovingOn webhook delivery");
  const [claimDomain, setClaimDomain] = useState("service_delivery");
  const [claimedStatus, setClaimedStatus] = useState("verified");
  const [providedProofs, setProvidedProofs] = useState("service_config");
  const [whatWasTested, setWhatWasTested] = useState("Webhook URL and signing secret configured");
  const [whereItRan, setWhereItRan] = useState("local-dev");
  const [unverifiedGaps, setUnverifiedGaps] = useState("Live provider delivery confirmation not yet observed");
  const [submitting, setSubmitting] = useState(false);

  const fetchSummary = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/evidence-over-optimism/summary`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: EvidenceSummary = await res.json();
      setSummary(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load evidence summary");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchSummary();
  }, []);

  const handleRecordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/evidence-over-optimism/records`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          feature,
          claim_domain: claimDomain,
          claimed_status: claimedStatus,
          provided_proofs: providedProofs
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          what_was_tested: whatWasTested,
          where_it_ran: whereItRan,
          unverified_gaps: unverifiedGaps
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
          recorded_by: "dashboard-operator",
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${res.status}`);
      }
      await fetchSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to record evidence");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading && !summary) {
    return <div className="p-6 text-slate-300">Loading Evidence over Optimism governance...</div>;
  }

  return (
    <div className="space-y-6 p-6 text-slate-100">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-white">
            Evidence Over Optimism (PR 1.11)
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Enforces strict proof requirements: downgrades optimistic status claims and tracks exactly what was tested, where it ran, and what remains unverified.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void fetchSummary()}
          className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm font-medium text-slate-200 hover:bg-slate-700"
        >
          Refresh Ledger
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {summary && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs uppercase tracking-wider text-slate-400">Total Evidence Records</div>
              <div className="mt-2 text-2xl font-semibold text-white">{summary.total_records}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs uppercase tracking-wider text-slate-400">Verified / Ready</div>
              <div className="mt-2 text-2xl font-semibold text-emerald-400">{summary.verified_or_ready_count}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs uppercase tracking-wider text-slate-400">Optimism Downgrades</div>
              <div className="mt-2 text-2xl font-semibold text-amber-400">{summary.optimism_downgraded_count}</div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs uppercase tracking-wider text-slate-400">Open Unverified Gaps</div>
              <div className="mt-2 text-2xl font-semibold text-rose-400">{summary.total_unverified_gaps}</div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
              <h2 className="text-base font-semibold text-white">Anti-Optimism Rules</h2>
              <ul className="mt-3 space-y-3">
                {summary.rules.map((rule) => (
                  <li key={rule.rule_id} className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
                    <div className="text-sm font-medium text-slate-100">{rule.principle}</div>
                    <div className="mt-1 flex flex-wrap gap-2 text-xs text-slate-400">
                      <span>Domain: <code className="text-cyan-300">{rule.claim_domain}</code></span>
                      <span>Required Proof: <code className="text-emerald-300">{rule.required_proof}</code></span>
                      <span>Max Without Proof: <code className="text-amber-300">{rule.max_status_without_required_proof}</code></span>
                    </div>
                  </li>
                ))}
              </ul>
            </div>

            <form onSubmit={handleRecordSubmit} className="rounded-xl border border-slate-800 bg-slate-900/70 p-5 space-y-3">
              <h2 className="text-base font-semibold text-white">Evaluate &amp; Record Evidence Claim</h2>
              <div>
                <label className="block text-xs text-slate-400">Feature / Workflow</label>
                <input
                  value={feature}
                  onChange={(e) => setFeature(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                  required
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-400">Claim Domain</label>
                  <select
                    value={claimDomain}
                    onChange={(e) => setClaimDomain(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                  >
                    <option value="e2e_workflow">e2e_workflow</option>
                    <option value="service_delivery">service_delivery</option>
                    <option value="disaster_recovery">disaster_recovery</option>
                    <option value="audit_replication">audit_replication</option>
                    <option value="ui_action">ui_action</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs text-slate-400">Claimed Status</label>
                  <select
                    value={claimedStatus}
                    onChange={(e) => setClaimedStatus(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                  >
                    <option value="implemented">implemented</option>
                    <option value="simulated">simulated</option>
                    <option value="tested">tested</option>
                    <option value="verified">verified</option>
                    <option value="production_ready">production_ready</option>
                    <option value="blocked">blocked</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-xs text-slate-400">Provided Proofs (comma-separated)</label>
                <input
                  value={providedProofs}
                  onChange={(e) => setProvidedProofs(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs text-slate-400">What Was Tested</label>
                  <input
                    value={whatWasTested}
                    onChange={(e) => setWhatWasTested(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                    required
                  />
                </div>
                <div>
                  <label className="block text-xs text-slate-400">Where It Ran</label>
                  <input
                    value={whereItRan}
                    onChange={(e) => setWhereItRan(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                    required
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs text-slate-400">Unverified Gaps (one per line)</label>
                <textarea
                  value={unverifiedGaps}
                  onChange={(e) => setUnverifiedGaps(e.target.value)}
                  rows={2}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
                />
              </div>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-lg bg-cyan-600 px-4 py-2 text-sm font-medium text-white hover:bg-cyan-500 disabled:opacity-50"
              >
                {submitting ? "Evaluating..." : "Evaluate & Record Evidence"}
              </button>
            </form>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
            <h2 className="text-base font-semibold text-white">Evidence Ledger</h2>
            <div className="mt-3 space-y-3">
              {summary.records.map((rec) => (
                <div key={rec.record_id} className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-medium text-white">{rec.feature}</div>
                    <div className="flex items-center gap-2 text-xs">
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-300">
                        Claimed: {rec.claimed_status}
                      </span>
                      <span
                        className={`rounded px-2 py-0.5 font-medium ${
                          rec.downgraded
                            ? "bg-amber-500/20 text-amber-300"
                            : "bg-emerald-500/20 text-emerald-300"
                        }`}
                      >
                        Effective: {rec.effective_status}
                      </span>
                    </div>
                  </div>
                  <div className="mt-2 grid grid-cols-1 gap-2 text-xs text-slate-300 md:grid-cols-2">
                    <div><span className="text-slate-500">Tested:</span> {rec.what_was_tested}</div>
                    <div><span className="text-slate-500">Environment:</span> {rec.where_it_ran}</div>
                  </div>
                  {rec.missing_proofs.length > 0 && (
                    <div className="mt-2 text-xs text-amber-300">
                      Missing required proof: {rec.missing_proofs.join(", ")}
                    </div>
                  )}
                  {rec.unverified_gaps.length > 0 && (
                    <div className="mt-2 text-xs text-rose-300">
                      Unverified gaps: {rec.unverified_gaps.join("; ")}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
};
