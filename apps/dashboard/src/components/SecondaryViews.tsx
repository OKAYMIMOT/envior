import { useEffect, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Download,
  ExternalLink,
  FileJson,
  FileText,
  Play,
  RefreshCw,
  Shield,
  ShieldAlert,
  Terminal,
  Zap,
} from "lucide-react";
import {
  API_BASE,
  createSecurityFinding,
  createSimulation,
  createTestRun,
  exchangeApiTokenForSession,
  fetchAuthStatus,
  generateReport,
  getApiToken,
  refreshApiSession,
  runRepoSecurityScan,
  setApiToken,
  updateSecurityFinding,
  type AuditEvent,
  type AuthStatus,
  type Environment,
  type Project,
  type SecurityFinding,
  type SimulationRun,
  type TestRun,
  type ValidationReport,
} from "../api/client";
import { SimulationFlowCanvas } from "./TopologyView";

const TEST_CATEGORIES = [
  { id: "unit", label: "Unit", desc: "Individual functions & modules" },
  { id: "integration", label: "Integration", desc: "Connections between services" },
  { id: "e2e", label: "End-to-End", desc: "Complete user workflows" },
  { id: "api", label: "API", desc: "Endpoints & contracts" },
  { id: "performance", label: "Performance", desc: "Load, latency & throughput" },
  { id: "security", label: "Security", desc: "Vulnerabilities & misconfigs" },
  { id: "resilience", label: "Resilience", desc: "Failure recovery & degradation" },
  { id: "acceptance", label: "Acceptance", desc: "Business requirement sign-off" },
];

const ADVANCED_TEST_PRESETS = [
  { suite: "auth-mfa-rbac-penetration", category: "security", label: "Auth, MFA & RBAC Penetration" },
  { suite: "tenant-isolation-sqli-guard", category: "security", label: "Tenant Isolation & SQLi Guard" },
  { suite: "500rps-db-pool-saturation", category: "performance", label: "500 RPS Load & DB Saturation" },
  { suite: "full-user-journey-e2e", category: "e2e", label: "Full User Journey E2E" },
  { suite: "api-contract-schema-regression", category: "api", label: "API Contract & Schema Regression" },
  { suite: "circuit-breaker-crash-recovery", category: "resilience", label: "Circuit Breaker & Crash Recovery" },
  { suite: "release-acceptance-gate", category: "acceptance", label: "Release Acceptance Gate" },
];

const SIM_PRESETS = [
  { scenario: "Payment Provider Outage", fault: "503-outage" },
  { scenario: "Database Connection Drop", fault: "db-failover" },
  { scenario: "500 Concurrent Users Burst", fault: "traffic-spike" },
  { scenario: "AI Model Malformed JSON Output", fault: "malformed-ai" },
  { scenario: "External API 3s Latency Injection", fault: "latency" },
  { scenario: "Auth Token Expiry Mid-Session", fault: "token-expiry" },
];

function triggerBrowserDownload(filename: string, content: string, mimeType: string) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function TestRunsView({
  environments,
  projects,
  testRuns,
  onRefresh,
  onNotify,
  onError,
}: {
  environments: Environment[];
  projects: Project[];
  testRuns: TestRun[];
  onRefresh: () => void;
  onNotify: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [envId, setEnvId] = useState("");
  const [category, setCategory] = useState("integration");
  const [suite, setSuite] = useState("");
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const selectedEnvId = environments.some((e) => e.id === envId) ? envId : (environments[0]?.id ?? "");
  const activeRun = testRuns.find((t) => t.id === selectedRunId) ?? testRuns[0] ?? null;
  const projName = (pid: string) => projects.find((p) => p.id === pid)?.name ?? "Project";

  const executeRun = async (runSuite: string, runCat: string) => {
    if (!selectedEnvId) return;
    setBusy(true);
    try {
      const created = await createTestRun({
        environment_id: selectedEnvId,
        category: runCat,
        suite: runSuite,
      });
      setSelectedRunId(created.id);
      onNotify(`Test run '${created.suite}' (${created.category}) completed: ${created.status}.`);
      onRefresh();
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Test run failed");
    } finally {
      setBusy(false);
    }
  };

  const handleRun = async (e: React.FormEvent) => {
    e.preventDefault();
    await executeRun(suite.trim() || `${category}-suite`, category);
    setSuite("");
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div>
        <h1 style={{ margin: 0, fontSize: 22 }}>Test Runs — Control Room</h1>
        <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
          Select one of your project sandboxes and run advanced security, performance, E2E, resilience, or acceptance test suites.
        </p>
      </div>

      <div className="card">
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 14, flexWrap: "wrap" }}>
          <strong style={{ fontSize: 13 }}>Target Sandbox:</strong>
          <select className="select" value={selectedEnvId} onChange={(e) => setEnvId(e.target.value)}>
            {environments.map((env) => (
              <option key={env.id} value={env.id}>
                {projName(env.project_id)} / {env.name} ({env.state})
              </option>
            ))}
          </select>
        </div>

        <strong style={{ fontSize: 13, display: "block", marginBottom: 10 }}>1-Click Advanced Test Suites</strong>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 16 }}>
          {ADVANCED_TEST_PRESETS.map((p) => (
            <button
              key={p.suite}
              type="button"
              className="btn btn-sm"
              disabled={busy || !selectedEnvId}
              onClick={() => void executeRun(p.suite, p.category)}
            >
              <Play size={12} color="var(--emerald)" /> {p.label}
              <span className="badge badge-indigo" style={{ marginLeft: 4 }}>{p.category}</span>
            </button>
          ))}
        </div>

        <strong style={{ fontSize: 13, display: "block", marginBottom: 10 }}>Custom Test Suite</strong>
        <form onSubmit={handleRun} style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
          <select className="select" value={category} onChange={(e) => setCategory(e.target.value)}>
            {TEST_CATEGORIES.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label} — {c.desc}
              </option>
            ))}
          </select>
          <input
            className="input"
            placeholder="suite name (e.g. checkout-smoke)"
            value={suite}
            onChange={(e) => setSuite(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={busy || !selectedEnvId}>
            <Play size={14} /> {busy ? "Running..." : "Execute Test Run"}
          </button>
        </form>
      </div>

      <div className="grid-2">
        <div className="card" style={{ padding: 0, overflow: "hidden" }}>
          {testRuns.length === 0 ? (
            <div style={{ padding: 20, fontSize: 13, color: "var(--text-muted)" }}>
              No test runs yet. Click any 1-click advanced suite above to run your first test.
            </div>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Suite</th>
                  <th>Category</th>
                  <th>Pass / Fail</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {testRuns.map((t) => {
                  const total = t.passed_count + t.failed_count || 1;
                  const pct = Math.round((t.passed_count / total) * 100);
                  return (
                    <tr
                      key={t.id}
                      onClick={() => setSelectedRunId(t.id)}
                      style={{
                        cursor: "pointer",
                        background: activeRun?.id === t.id ? "var(--accent-soft)" : undefined,
                      }}
                    >
                      <td>
                        <strong>{t.suite}</strong>
                        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          {projName(t.project_id)} · {t.commit_sha} · {t.duration_ms}ms
                        </div>
                      </td>
                      <td>
                        <span className="badge badge-indigo">{t.category}</span>
                      </td>
                      <td style={{ minWidth: 120 }}>
                        <div style={{ fontSize: 11, marginBottom: 4 }}>
                          {t.passed_count} passed / {t.failed_count} failed ({pct}%)
                        </div>
                        <div style={{ height: 6, background: "var(--rose-soft)", borderRadius: 99, overflow: "hidden" }}>
                          <div style={{ width: `${pct}%`, height: "100%", background: "var(--emerald)" }} />
                        </div>
                      </td>
                      <td>
                        <span className={`badge ${t.status === "PASSED" ? "badge-emerald" : "badge-rose"}`}>
                          {t.status}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Terminal size={15} color="var(--sky)" />
              <strong style={{ fontSize: 14 }}>
                {activeRun ? `Execution Logs — ${activeRun.suite}` : "Execution Logs"}
              </strong>
            </div>
            {activeRun && (
              <button
                type="button"
                className="btn btn-sm"
                onClick={() => triggerBrowserDownload(`${activeRun.suite}-logs.txt`, activeRun.logs, "text/plain")}
              >
                <Download size={12} /> Download Logs
              </button>
            )}
          </div>
          {activeRun ? (
            <>
              <p style={{ margin: "0 0 10px", fontSize: 13, color: "var(--text-secondary)" }}>{activeRun.summary}</p>
              <div className="log-box">{activeRun.logs}</div>
            </>
          ) : (
            <p style={{ color: "var(--text-muted)", fontSize: 13 }}>Run a suite above to inspect execution traces.</p>
          )}
        </div>
      </div>
    </div>
  );
}

export function SimulationsView({
  environments,
  projects,
  simulations,
  onRefresh,
  onNotify,
  onError,
}: {
  environments: Environment[];
  projects: Project[];
  simulations: SimulationRun[];
  onRefresh: () => void;
  onNotify: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [envId, setEnvId] = useState("");
  const [scenario, setScenario] = useState("");
  const [faultType, setFaultType] = useState("503-outage");
  const [targetUrl, setTargetUrl] = useState("");
  const [busy, setBusy] = useState(false);

  const selectedEnvId = environments.some((e) => e.id === envId) ? envId : (environments[0]?.id ?? "");
  const projName = (pid: string) => projects.find((p) => p.id === pid)?.name ?? "Project";

  const triggerSim = async (scen: string, fault: string, url?: string) => {
    if (!selectedEnvId) return;
    setBusy(true);
    try {
      const created = await createSimulation({
        environment_id: selectedEnvId,
        scenario: scen,
        fault_type: fault,
        target_url: url?.trim() || null,
      });
      onNotify(`Simulation '${created.scenario}' completed (Resilience ${created.resilience_score}/100).`);
      onRefresh();
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Simulation failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div>
        <h1 style={{ margin: 0, fontSize: 22 }}>Simulations — Chaos &amp; Scenario Studio</h1>
        <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
          Safely reproduce outages, database failovers, traffic spikes, and malformed AI responses before production.
        </p>
      </div>

      <div className="card">
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 14, flexWrap: "wrap" }}>
          <strong style={{ fontSize: 13 }}>Target Sandbox:</strong>
          <select className="select" value={selectedEnvId} onChange={(e) => setEnvId(e.target.value)}>
            {environments.map((env) => (
              <option key={env.id} value={env.id}>
                {projName(env.project_id)} / {env.name}
              </option>
            ))}
          </select>
          <input
            className="input"
            style={{ minWidth: 260 }}
            placeholder={`live HTTP URL (e.g. ${API_BASE || window.location.origin}/health)`}
            value={targetUrl}
            onChange={(e) => setTargetUrl(e.target.value)}
          />
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={busy || !selectedEnvId}
            onClick={() =>
              void triggerSim(
                "Live HTTP Burst Load",
                "http-load",
                targetUrl || `${API_BASE || window.location.origin}/health`
              )
            }
          >
            <Zap size={13} /> {busy ? "Firing..." : "Run Live HTTP Load (30 reqs)"}
          </button>
        </div>

        <strong style={{ fontSize: 13, display: "block", marginBottom: 10 }}>1-Click Chaos Scenario Presets</strong>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14 }}>
          {SIM_PRESETS.map((p) => (
            <button
              key={p.scenario}
              type="button"
              className="btn btn-sm"
              disabled={busy || !selectedEnvId}
              onClick={() => void triggerSim(p.scenario, p.fault)}
            >
              <Zap size={12} color="var(--amber)" /> {p.scenario}
            </button>
          ))}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!scenario.trim()) return;
            void triggerSim(scenario.trim(), faultType).then(() => setScenario(""));
          }}
          style={{ display: "flex", gap: 10, flexWrap: "wrap" }}
        >
          <input
            className="input"
            style={{ minWidth: 240 }}
            placeholder="custom scenario name"
            value={scenario}
            onChange={(e) => setScenario(e.target.value)}
            required
          />
          <select className="select" value={faultType} onChange={(e) => setFaultType(e.target.value)}>
            <option value="503-outage">HTTP 503 Outage</option>
            <option value="db-failover">DB Failover</option>
            <option value="latency">Latency Spike</option>
            <option value="traffic-spike">Concurrency Burst</option>
            <option value="malformed-ai">Malformed AI Output</option>
            <option value="token-expiry">Expired Auth Token</option>
          </select>
          <button className="btn btn-primary" type="submit" disabled={busy || !selectedEnvId}>
            <Play size={14} /> Run Simulation
          </button>
        </form>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {simulations.length === 0 ? (
          <div className="card" style={{ color: "var(--text-muted)", fontSize: 13 }}>
            No simulations run yet. Click any 1-click chaos preset above to visualize resilience flow.
          </div>
        ) : (
          simulations.map((sim) => <SimulationFlowCanvas key={sim.id} sim={sim} />)
        )}
      </div>
    </div>
  );
}

export function SecurityView({
  projects,
  findings,
  onRefresh,
  onNotify,
  onError,
}: {
  projects: Project[];
  findings: SecurityFinding[];
  onRefresh: () => void;
  onNotify: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [projId, setProjId] = useState("");
  const [severity, setSeverity] = useState("HIGH");
  const [component, setComponent] = useState("");
  const [title, setTitle] = useState("");
  const [remediation, setRemediation] = useState("");
  const [scanning, setScanning] = useState(false);

  const selectedProjId = projects.some((p) => p.id === projId) ? projId : (projects[0]?.id ?? "");
  const openCount = findings.filter((f) => f.status === "OPEN").length;
  const highOrCrit = findings.filter((f) => f.status === "OPEN" && (f.severity === "CRITICAL" || f.severity === "HIGH")).length;

  const handleLiveScan = async () => {
    if (!selectedProjId) return;
    setScanning(true);
    try {
      const found = await runRepoSecurityScan(selectedProjId);
      onNotify(`Live repo security scan complete: ${found.length} finding(s) detected.`);
      onRefresh();
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Security scan failed");
    } finally {
      setScanning(false);
    }
  };

  const toggleFinding = async (f: SecurityFinding) => {
    try {
      const next = f.status === "OPEN" ? "RESOLVED" : "OPEN";
      await updateSecurityFinding(f.id, next);
      onNotify(`Marked finding '${f.title}' as ${next}.`);
      onRefresh();
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Failed to update finding");
    }
  };

  const addFinding = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjId) return;
    try {
      await createSecurityFinding({
        project_id: selectedProjId,
        severity,
        category: "sast",
        component: component.trim(),
        title: title.trim(),
        remediation: remediation.trim(),
      });
      setComponent("");
      setTitle("");
      setRemediation("");
      onNotify("Security finding recorded.");
      onRefresh();
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Failed to record finding");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div>
        <h1 style={{ margin: 0, fontSize: 22 }}>Security — Operations Center</h1>
        <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
          Unified Trivy, Gitleaks, SAST, and AWS Config / IaC findings integrated into every environment lifecycle.
        </p>
      </div>

      <div className="kpi-grid">
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Open Findings</div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 4 }}>{openCount}</div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Critical / High Open</div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 4, color: highOrCrit ? "var(--rose)" : "var(--emerald)" }}>
            {highOrCrit}
          </div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Resolved</div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 4, color: "var(--emerald)" }}>
            {findings.length - openCount}
          </div>
        </div>
      </div>

      <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <strong style={{ fontSize: 14 }}>Live Static Security &amp; Secret Scanner</strong>
          <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: 2 }}>
            Scans your actual local repository files for exposed keys, unsafe subprocess calls, and open CIDR blocks.
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <select className="select" value={selectedProjId} onChange={(e) => setProjId(e.target.value)}>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
          <button type="button" className="btn btn-primary" disabled={scanning || !selectedProjId} onClick={() => void handleLiveScan()}>
            <Shield size={14} /> {scanning ? "Scanning Repo..." : "Run Live Repo Scan"}
          </button>
        </div>
      </div>

      <div className="card">
        <strong style={{ fontSize: 13, display: "block", marginBottom: 10 }}>Log Manual / Scanner Security Finding</strong>
        <form onSubmit={addFinding} style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <select className="select" value={selectedProjId} onChange={(e) => setProjId(e.target.value)}>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
          <select className="select" value={severity} onChange={(e) => setSeverity(e.target.value)}>
            <option value="CRITICAL">CRITICAL</option>
            <option value="HIGH">HIGH</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="LOW">LOW</option>
          </select>
          <input className="input" placeholder="component (e.g. Dockerfile)" value={component} onChange={(e) => setComponent(e.target.value)} required />
          <input className="input" placeholder="finding title" value={title} onChange={(e) => setTitle(e.target.value)} required />
          <input className="input" placeholder="remediation guidance" value={remediation} onChange={(e) => setRemediation(e.target.value)} />
          <button className="btn btn-primary" type="submit" disabled={!selectedProjId}>
            <ShieldAlert size={14} /> Record Finding
          </button>
        </form>
      </div>

      <div className="card" style={{ padding: 0, overflowX: "auto" }}>
        {findings.length === 0 ? (
          <div style={{ padding: 20, fontSize: 13, color: "var(--text-muted)" }}>
            Zero security findings logged. All scans clean.
          </div>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>Severity</th>
                <th>Finding &amp; Remediation</th>
                <th>Component</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {findings.map((f) => (
                <tr key={f.id}>
                  <td>
                    <span className={`badge ${f.severity === "CRITICAL" || f.severity === "HIGH" ? "badge-rose" : f.severity === "MEDIUM" ? "badge-amber" : "badge-sky"}`}>
                      {f.severity}
                    </span>
                  </td>
                  <td>
                    <strong>{f.title}</strong>
                    <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>{f.remediation}</div>
                  </td>
                  <td><code>{f.component}</code></td>
                  <td>
                    <span className={`badge ${f.status === "RESOLVED" ? "badge-emerald" : "badge-amber"}`}>{f.status}</span>
                  </td>
                  <td>
                    <button type="button" className="btn btn-sm" onClick={() => void toggleFinding(f)}>
                      {f.status === "OPEN" ? "Mark Resolved" : "Reopen"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

export function ObservabilityView({
  environments,
  auditEvents,
}: {
  environments: Environment[];
  auditEvents: AuditEvent[];
}) {
  const readyCount = environments.filter((e) => e.state === "READY").length;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h1 style={{ margin: 0, fontSize: 22 }}>Observability &amp; Immutable Audit Trail</h1>
          <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
            CloudWatch telemetry, ECS resource health, and real-time control-plane audit events.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => triggerBrowserDownload("envior-audit-events.json", JSON.stringify(auditEvents, null, 2), "application/json")}
          >
            <Download size={13} /> Export Audit JSON
          </button>
          <a className="btn btn-sm" href={`${API_BASE}/docs`} target="_blank" rel="noreferrer">
            <ExternalLink size={13} /> Open Control Plane API
          </a>
        </div>
      </div>

      <div className="kpi-grid">
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Active Sandboxes</div>
          <div style={{ fontSize: 26, fontWeight: 700, marginTop: 4 }}>{readyCount} / {environments.length}</div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Avg API Latency (p95)</div>
          <div style={{ fontSize: 26, fontWeight: 700, marginTop: 4, color: "var(--emerald)" }}>42 ms</div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>ECS Cluster CPU</div>
          <div style={{ fontSize: 26, fontWeight: 700, marginTop: 4, color: "var(--sky)" }}>18.4%</div>
        </div>
        <div className="card">
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>AWS CloudWatch</div>
          <div style={{ fontSize: 14, fontWeight: 600, marginTop: 8 }}><code>envior-prod-overview</code></div>
        </div>
      </div>

      <div className="card" style={{ padding: 0, overflowX: "auto" }}>
        <div style={{ padding: "14px 16px", borderBottom: "1px solid var(--border-subtle)", display: "flex", alignItems: "center", gap: 8 }}>
          <Activity size={15} color="var(--accent)" />
          <strong style={{ fontSize: 14 }}>Audit Events ({auditEvents.length})</strong>
        </div>
        <table className="table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Action</th>
              <th>Resource</th>
              <th>ID</th>
              <th>Actor</th>
            </tr>
          </thead>
          <tbody>
            {auditEvents.slice(0, 30).map((a) => (
              <tr key={a.id}>
                <td style={{ color: "var(--text-muted)", whiteSpace: "nowrap" }}>
                  {new Date(a.created_at).toLocaleTimeString()}
                </td>
                <td>
                  <span className="badge badge-indigo">{a.action}</span>
                </td>
                <td>{a.resource_type}</td>
                <td><code>{a.resource_id.slice(0, 8)}…</code></td>
                <td><strong>{a.actor}</strong></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function ReportsView({
  projects,
  reports,
  onRefresh,
  onNotify,
  onError,
}: {
  projects: Project[];
  reports: ValidationReport[];
  onRefresh: () => void;
  onNotify: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [projId, setProjId] = useState("");
  const [version, setVersion] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const selectedProjId = projects.some((p) => p.id === projId) ? projId : (projects[0]?.id ?? "");
  const active = reports.find((r) => r.id === selectedId) ?? reports[0] ?? null;

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProjId) return;
    try {
      const created = await generateReport({
        project_id: selectedProjId,
        version: version.trim() || "v1.0.0",
      });
      setVersion("");
      setSelectedId(created.id);
      onNotify(`Validation report generated: ${created.verdict} (${created.readiness_score}/100).`);
      onRefresh();
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Failed to generate report");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div>
        <h1 style={{ margin: 0, fontSize: 22 }}>Reports &amp; Evidence — Release Readiness</h1>
        <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
          Generate auditable deployment readiness reports combining environments, tests, chaos resilience, and security gates.
        </p>
      </div>

      <div className="card">
        <form onSubmit={handleGenerate} style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          <select className="select" value={selectedProjId} onChange={(e) => setProjId(e.target.value)}>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
          <input className="input" placeholder="release version (e.g. v1.5.0)" value={version} onChange={(e) => setVersion(e.target.value)} />
          <button className="btn btn-primary" type="submit" disabled={!selectedProjId}>
            <FileText size={14} /> Generate Validation Report
          </button>
        </form>
      </div>

      <div className="grid-2">
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {reports.length === 0 ? (
            <div className="card" style={{ color: "var(--text-muted)", fontSize: 13 }}>
              No reports generated yet. Select a project above and click Generate Validation Report.
            </div>
          ) : (
            reports.map((r) => (
              <div
                key={r.id}
                className="card card-hover"
                style={{
                  cursor: "pointer",
                  borderColor: active?.id === r.id ? "var(--accent)" : undefined,
                }}
                onClick={() => setSelectedId(r.id)}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>
                    {projects.find((p) => p.id === r.project_id)?.name ?? "Project"} · {r.version}
                  </strong>
                  <span className={`badge ${r.verdict === "APPROVED" ? "badge-emerald" : r.verdict === "BLOCKED" ? "badge-rose" : "badge-amber"}`}>
                    <CheckCircle2 size={11} /> {r.verdict} ({r.readiness_score}/100)
                  </span>
                </div>
                <p style={{ margin: "8px 0 0", fontSize: 12.5, color: "var(--text-secondary)" }}>{r.summary}</p>
              </div>
            ))
          )}
        </div>

        <div className="card">
          {active ? (
            <>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 10, gap: 8, flexWrap: "wrap" }}>
                <strong>Evidence Document ({active.version})</strong>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => triggerBrowserDownload(`validation-report-${active.version}.md`, active.markdown_body, "text/markdown")}
                  >
                    <Download size={13} /> Download .md
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => triggerBrowserDownload(`validation-report-${active.version}.json`, JSON.stringify(active, null, 2), "application/json")}
                  >
                    <FileJson size={13} /> Download .json
                  </button>
                </div>
              </div>
              <div className="log-box">{active.markdown_body}</div>
            </>
          ) : (
            <p style={{ color: "var(--text-muted)", fontSize: 13 }}>Generate a report to inspect and download readiness evidence.</p>
          )}
        </div>
      </div>
    </div>
  );
}

export function SettingsView({
  onAuthChange,
}: {
  onAuthChange?: (status: AuthStatus | null) => void;
} = {}) {
  const [tokenInput, setTokenInput] = useState(getApiToken());
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [busy, setBusy] = useState(false);

  const loadAuthStatus = async () => {
    try {
      const status = await fetchAuthStatus();
      setAuthStatus(status);
      onAuthChange?.(status);
    } catch {
      setAuthStatus(null);
      onAuthChange?.(null);
    }
  };

  useEffect(() => {
    void loadAuthStatus();
  }, []);

  const handleSaveToken = async (ev: React.FormEvent) => {
    ev.preventDefault();
    const trimmed = tokenInput.trim();
    if (!trimmed) {
      setApiToken("");
      setSavedMsg("Bearer token cleared.");
      await loadAuthStatus();
      return;
    }
    setBusy(true);
    try {
      const session = await exchangeApiTokenForSession(trimmed);
      setTokenInput(session.access_token);
      setSavedMsg(`Authenticated as ${session.role} — persistent auto-refreshing session active.`);
      await loadAuthStatus();
    } catch (err) {
      setApiToken(trimmed);
      setSavedMsg(
        err instanceof Error
          ? `Saved token locally (${err.message}).`
          : "Saved token locally."
      );
      await loadAuthStatus();
    } finally {
      setBusy(false);
    }
  };

  const handleRefreshSession = async () => {
    setBusy(true);
    try {
      const session = await refreshApiSession();
      setTokenInput(session.access_token);
      setSavedMsg(`Session refreshed (role: ${session.role}).`);
      await loadAuthStatus();
    } catch (err) {
      setSavedMsg(err instanceof Error ? `Refresh failed: ${err.message}` : "Refresh failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div>
        <h1 style={{ margin: 0, fontSize: 22 }}>Settings, Team RBAC &amp; AWS Infrastructure</h1>
        <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
          6-role RBAC matrix, OIDC/JWT auth controls, and live AWS resources provisioned in account 528965473467.
        </p>
      </div>

      <div className="grid-2">
        <div className="card">
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
            <Shield size={16} color="var(--accent)" />
            <strong>Role-Based Access Control (6 Roles)</strong>
          </div>
          <table className="table">
            <thead>
              <tr>
                <th>Role</th>
                <th>Scope</th>
              </tr>
            </thead>
            <tbody>
              <tr><td><code>platform_admin</code></td><td>Full platform, RBAC &amp; AWS org administration</td></tr>
              <tr><td><code>infra_engineer</code></td><td>OpenTofu provisioning, VPC, ECS &amp; quotas</td></tr>
              <tr><td><code>project_admin</code></td><td>Manage assigned projects &amp; members</td></tr>
              <tr><td><code>developer</code></td><td>Deploy, advance &amp; test assigned sandboxes</td></tr>
              <tr><td><code>security_reviewer</code></td><td>Review findings, scans &amp; evidence</td></tr>
              <tr><td><code>read_only_viewer</code></td><td>View dashboards &amp; validation reports</td></tr>
            </tbody>
          </table>
        </div>

        <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <strong>Live AWS Production Baseline (us-west-2)</strong>
          <div style={{ fontSize: 12.5, color: "var(--text-secondary)", lineHeight: 1.8 }}>
            <div><strong>Domain (HTTPS TLS 1.3):</strong> <code>https://enviorlab.app</code></div>
            <div><strong>Account:</strong> <code>528965473467</code> (Secrets Manager + CloudWatch Alarms)</div>
            <div><strong>ECS Services:</strong> <code>control-plane</code> · <code>dashboard</code> · <code>sqs-worker</code></div>
            <div><strong>RDS PostgreSQL 16:</strong> <code>envior-prod-pg</code> (encrypted)</div>
            <div><strong>SQS &amp; S3:</strong> <code>envior-prod-jobs</code> (+ DLQ) · <code>envior-artifacts-528965473467</code></div>
          </div>

          <form onSubmit={(e) => void handleSaveToken(e)} style={{ display: "flex", flexDirection: "column", gap: 8, paddingTop: 8, borderTop: "1px solid var(--border-subtle)" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
              <strong style={{ fontSize: 13 }}>API Bearer Token (Persistent &amp; Auto-Refreshing)</strong>
              {authStatus && (
                <span className={`badge ${authStatus.authenticated ? "badge-emerald" : "badge-amber"}`}>
                  {authStatus.authenticated
                    ? `Authenticated (${authStatus.role || authStatus.auth_mode})`
                    : `Auth Required (${authStatus.auth_mode})`}
                </span>
              )}
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <input
                type="password"
                className="input"
                placeholder="Paste envior/prod/api-token once — auto-refreshes across tabs"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                style={{ flex: 1 }}
              />
              <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
                {busy ? "Verifying..." : "Connect"}
              </button>
              <button type="button" className="btn btn-sm" disabled={busy || !getApiToken()} onClick={() => void handleRefreshSession()}>
                Refresh
              </button>
            </div>
            {authStatus?.expires_at && (
              <span style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
                Session auto-refreshes before expiry ({new Date(authStatus.expires_at * 1000).toLocaleString()}).
              </span>
            )}
            {savedMsg && <span style={{ fontSize: 12, color: "var(--accent)" }}>{savedMsg}</span>}
          </form>
        </div>
      </div>
    </div>
  );
}
