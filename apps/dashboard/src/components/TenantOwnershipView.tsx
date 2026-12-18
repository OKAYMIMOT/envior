import { useEffect, useState } from "react";
import { Building2, CheckCircle2, Lock, Play, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { API_BASE } from "../api/client";

interface TablePolicy {
  table_name: string;
  tenant_column: string;
  rls_enabled: boolean;
  rls_forced: boolean;
  policy_name: string;
  policy_expression: string;
  owner_fk_enforced: boolean;
  is_compliant: boolean;
}

interface TenantRecord {
  record_id: string;
  table_name: string;
  owner_org_id: string;
  resource_type: string;
  label: string;
  created_by: string;
}

interface AccessDecision {
  decision_id: string;
  timestamp: string;
  actor_user_id: string;
  session_org_id: string;
  record_id: string;
  record_owner_org_id: string;
  table_name: string;
  action: string;
  allowed: boolean;
  database_rls_passed: boolean;
  application_auth_passed: boolean;
  enforcement_layer: string;
  reason: string;
  is_cross_tenant: boolean;
}

interface IsolationSuiteResult {
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  all_passed: boolean;
  executed_at: string;
  results: {
    name: string;
    expected_allowed: boolean;
    actual_allowed: boolean;
    passed: boolean;
    enforcement_layer: string;
    reason: string;
  }[];
}

interface TenantOwnershipSummary {
  pr: string;
  title: string;
  organizations_count: number;
  owned_records_count: number;
  tables_total: number;
  tables_rls_compliant: number;
  rls_compliance_pct: number;
  runtime_role: {
    role_name: string;
    bypass_rls: boolean;
    is_superuser: boolean;
    is_restricted: boolean;
  };
  audit_decisions_total: number;
  cross_tenant_attempts: number;
  cross_tenant_denied: number;
  active_cross_tenant_grants: number;
  table_policies: TablePolicy[];
  records: TenantRecord[];
  recent_decisions: AccessDecision[];
}

export function TenantOwnershipView() {
  const [summary, setSummary] = useState<TenantOwnershipSummary | null>(null);
  const [suite, setSuite] = useState<IsolationSuiteResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [runningSuite, setRunningSuite] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadSummary = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/tenant-ownership/summary`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as TenantOwnershipSummary;
      setSummary(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load tenant ownership data");
    } finally {
      setLoading(false);
    }
  };

  const runSuite = async () => {
    setRunningSuite(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/tenant-ownership/isolation-suite`, { method: "POST" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as IsolationSuiteResult;
      setSuite(data);
      await loadSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to run isolation test suite");
    } finally {
      setRunningSuite(false);
    }
  };

  useEffect(() => {
    void loadSummary();
  }, []);

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 pb-4 dark:border-slate-800">
        <div>
          <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-indigo-600 dark:text-indigo-400">
            <Building2 className="h-4 w-4" />
            <span>PR 1.13 — Tenant Ownership</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold text-slate-900 dark:text-slate-100">
            Tenant Ownership &amp; Forced RLS Enforcement
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Explicit organization ownership, forced PostgreSQL RLS policies, restricted runtime DB role,
            and dual-layer cross-tenant isolation verification.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadSummary()}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
          <button
            type="button"
            onClick={() => void runSuite()}
            disabled={runningSuite}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Play className="h-4 w-4" />
            {runningSuite ? "Running Isolation Suite..." : "Run Cross-Tenant Isolation Suite"}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-red-300 bg-red-50 p-4 text-sm text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300">
          {error}
        </div>
      )}

      {summary && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-xs font-medium text-slate-500">Forced RLS Coverage</div>
              <div className="mt-1 text-2xl font-bold text-emerald-600 dark:text-emerald-400">
                {summary.rls_compliance_pct}%
              </div>
              <div className="mt-1 text-xs text-slate-500">
                {summary.tables_rls_compliant} / {summary.tables_total} tables compliant
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-xs font-medium text-slate-500">Runtime DB Role</div>
              <div className="mt-1 flex items-center gap-2 text-lg font-bold text-slate-900 dark:text-slate-100">
                <Lock className="h-4 w-4 text-emerald-500" />
                {summary.runtime_role.role_name}
              </div>
              <div className="mt-1 text-xs text-emerald-600 dark:text-emerald-400">
                {summary.runtime_role.is_restricted ? "NOBYPASSRLS · Restricted" : "UNRESTRICTED RISK"}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-xs font-medium text-slate-500">Organizations &amp; Records</div>
              <div className="mt-1 text-2xl font-bold text-slate-900 dark:text-slate-100">
                {summary.organizations_count} orgs
              </div>
              <div className="mt-1 text-xs text-slate-500">
                {summary.owned_records_count} explicitly owned records
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-xs font-medium text-slate-500">Cross-Tenant Denials</div>
              <div className="mt-1 text-2xl font-bold text-indigo-600 dark:text-indigo-400">
                {summary.cross_tenant_denied} / {summary.cross_tenant_attempts}
              </div>
              <div className="mt-1 text-xs text-slate-500">
                {summary.audit_decisions_total} total audited decisions
              </div>
            </div>
          </div>

          {suite && (
            <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-center justify-between">
                <h2 className="flex items-center gap-2 text-base font-semibold text-slate-900 dark:text-slate-100">
                  {suite.all_passed ? (
                    <ShieldCheck className="h-5 w-5 text-emerald-500" />
                  ) : (
                    <ShieldAlert className="h-5 w-5 text-red-500" />
                  )}
                  Cross-Tenant Isolation Verification ({suite.passed_cases}/{suite.total_cases} Passed)
                </h2>
                <span className="text-xs text-slate-500">{suite.executed_at}</span>
              </div>
              <div className="mt-3 space-y-2">
                {suite.results.map((r) => (
                  <div
                    key={r.name}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-sm dark:border-slate-800 dark:bg-slate-950"
                  >
                    <div className="flex items-center gap-2">
                      <CheckCircle2
                        className={`h-4 w-4 ${r.passed ? "text-emerald-500" : "text-red-500"}`}
                      />
                      <span className="font-medium text-slate-900 dark:text-slate-100">{r.name}</span>
                    </div>
                    <span className="text-xs text-slate-600 dark:text-slate-400">{r.reason}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
            <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">
              PostgreSQL Forced RLS Table Policies
            </h2>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 text-xs uppercase text-slate-500 dark:border-slate-800">
                  <tr>
                    <th className="py-2 pr-4">Table</th>
                    <th className="py-2 pr-4">Tenant Column</th>
                    <th className="py-2 pr-4">RLS Enabled</th>
                    <th className="py-2 pr-4">RLS Forced</th>
                    <th className="py-2 pr-4">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {summary.table_policies.map((p) => (
                    <tr key={p.table_name}>
                      <td className="py-2 pr-4 font-mono text-xs font-medium text-slate-900 dark:text-slate-100">
                        {p.table_name}
                      </td>
                      <td className="py-2 pr-4 font-mono text-xs text-slate-600 dark:text-slate-400">
                        {p.tenant_column}
                      </td>
                      <td className="py-2 pr-4">{p.rls_enabled ? "Yes" : "No"}</td>
                      <td className="py-2 pr-4">{p.rls_forced ? "Yes" : "No"}</td>
                      <td className="py-2 pr-4">
                        <span
                          className={`inline-flex rounded-full px-2 py-0.5 text-xs font-medium ${
                            p.is_compliant
                              ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
                              : "bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300"
                          }`}
                        >
                          {p.is_compliant ? "Compliant" : "Non-Compliant"}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
