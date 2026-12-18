import { useEffect, useState } from "react";
import { CheckCircle2, FileSearch, GitBranch, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { API_BASE } from "../api/client";

interface CommitSummary {
  sha: string;
  subject: string;
  author: string;
  date: string;
}

interface RepoSnapshot {
  repo_path: string;
  captured_at: string;
  branch: string;
  head_sha: string;
  is_dirty: boolean;
  modified_files: string[];
  untracked_files: string[];
  recent_commits: CommitSummary[];
  python_file_count: number;
  test_file_count: number;
  migration_file_count: number;
  workflow_file_count: number;
  dashboard_component_count: number;
}

interface FeatureTruthAudit {
  feature_id: string;
  name: string;
  status: string;
  existing_files: string[];
  missing_files: string[];
  existing_tests: string[];
  missing_tests: string[];
  simulated_hits: string[];
  evidence_ids: string[];
  notes: string[];
  audited_at: string;
}

interface EvidenceRecord {
  evidence_id: string;
  kind: string;
  target: string;
  summary: string;
  recorded_at: string;
  exit_code: number | null;
  commit_sha: string | null;
}

interface TruthReport {
  snapshot: RepoSnapshot;
  audits: FeatureTruthAudit[];
  evidence: EvidenceRecord[];
}

export function RepoTruthView() {
  const [report, setReport] = useState<TruthReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [featureName, setFeatureName] = useState("");
  const [expectedFile, setExpectedFile] = useState("");
  const [auditing, setAuditing] = useState(false);

  const loadReport = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/repo-truth/report`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: TruthReport = await res.json();
      setReport(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load repository truth report");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadReport();
  }, []);

  const handleAudit = async () => {
    if (!featureName.trim() || !expectedFile.trim()) return;
    setAuditing(true);
    try {
      const res = await fetch(`${API_BASE}/api/v1/repo-truth/audit-feature`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          feature_id: featureName.trim().toLowerCase().replace(/\s+/g, "-"),
          name: featureName.trim(),
          expected_files: expectedFile
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
        }),
      });
      if (!res.ok) throw new Error(`Audit failed: HTTP ${res.status}`);
      setFeatureName("");
      setExpectedFile("");
      await loadReport();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Feature audit failed");
    } finally {
      setAuditing(false);
    }
  };

  const snap = report?.snapshot;

  return (
    <div className="space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-slate-100">
            Repository Truth Engine
          </h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            PR 1.8 — Authoritative repository inspection, feature verification, and evidence-backed claim auditing.
          </p>
        </div>
        <button
          onClick={() => void loadReport()}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          Refresh Truth
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-red-300 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300">
          {error}
        </div>
      )}

      {snap && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-500">
                <GitBranch className="h-3.5 w-3.5" /> Branch / HEAD
              </div>
              <div className="mt-1 text-lg font-semibold text-slate-900 dark:text-slate-100">
                {snap.branch}
              </div>
              <div className="font-mono text-xs text-slate-500">{snap.head_sha}</div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-xs font-medium text-slate-500">Working Tree</div>
              <div className="mt-1 flex items-center gap-1.5 text-lg font-semibold">
                {snap.is_dirty ? (
                  <>
                    <ShieldAlert className="h-4 w-4 text-amber-500" />
                    <span className="text-amber-600 dark:text-amber-400">Dirty</span>
                  </>
                ) : (
                  <>
                    <ShieldCheck className="h-4 w-4 text-emerald-500" />
                    <span className="text-emerald-600 dark:text-emerald-400">Clean</span>
                  </>
                )}
              </div>
              <div className="text-xs text-slate-500">
                {snap.modified_files.length} mod · {snap.untracked_files.length} untracked
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-xs font-medium text-slate-500">Python / Tests</div>
              <div className="mt-1 text-lg font-semibold text-slate-900 dark:text-slate-100">
                {snap.python_file_count} / {snap.test_file_count}
              </div>
              <div className="text-xs text-slate-500">Source & test modules</div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-xs font-medium text-slate-500">Migrations / CI</div>
              <div className="mt-1 text-lg font-semibold text-slate-900 dark:text-slate-100">
                {snap.migration_file_count} / {snap.workflow_file_count}
              </div>
              <div className="text-xs text-slate-500">Schema & workflow files</div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <div className="text-xs font-medium text-slate-500">Dashboard Views</div>
              <div className="mt-1 text-lg font-semibold text-slate-900 dark:text-slate-100">
                {snap.dashboard_component_count}
              </div>
              <div className="text-xs text-slate-500">UI components</div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-slate-100">
                <FileSearch className="h-4 w-4 text-indigo-500" /> Audit Feature Against Repo Truth
              </h2>
              <div className="space-y-3">
                <input
                  type="text"
                  placeholder="Feature name (e.g. Repo Truth Engine)"
                  value={featureName}
                  onChange={(e) => setFeatureName(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
                />
                <input
                  type="text"
                  placeholder="Expected file paths (comma-separated, e.g. workers/intelligence/repo_truth.py)"
                  value={expectedFile}
                  onChange={(e) => setExpectedFile(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
                />
                <button
                  onClick={() => void handleAudit()}
                  disabled={auditing || !featureName.trim() || !expectedFile.trim()}
                  className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <CheckCircle2 className="h-4 w-4" />
                  {auditing ? "Auditing..." : "Verify in Repository"}
                </button>
              </div>

              {report.audits.length > 0 && (
                <div className="mt-4 space-y-2">
                  {report.audits.map((a) => (
                    <div
                      key={a.feature_id}
                      className="rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-slate-900 dark:text-slate-100">{a.name}</span>
                        <span className="rounded bg-slate-100 px-2 py-0.5 font-mono uppercase text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          {a.status}
                        </span>
                      </div>
                      <div className="mt-1 text-slate-500">
                        Found: {a.existing_files.length} · Missing: {a.missing_files.length}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
              <h2 className="mb-3 text-sm font-semibold text-slate-900 dark:text-slate-100">
                Recent Authoritative Commits
              </h2>
              <div className="space-y-2">
                {snap.recent_commits.map((c) => (
                  <div
                    key={c.sha}
                    className="flex items-start justify-between gap-3 rounded-lg border border-slate-100 p-2.5 text-xs dark:border-slate-800"
                  >
                    <div>
                      <span className="font-mono font-semibold text-indigo-600 dark:text-indigo-400">
                        {c.sha}
                      </span>{" "}
                      <span className="text-slate-800 dark:text-slate-200">{c.subject}</span>
                    </div>
                    <span className="shrink-0 text-slate-400">{c.date}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
