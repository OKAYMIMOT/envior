import {
  Activity,
  AlertTriangle,
  Bell,
  ChevronDown,
  ChevronUp,
  FileCode2,
  GitCommit,
  Info,
  ListTodo,
  RefreshCw,
  Terminal,
  X,
} from "lucide-react";
import type {
  AuditEvent,
  Environment,
  Project,
  ShellActivityTab,
  SimulationRun,
  TestRun,
} from "../api/client";

export interface ContextInspectorProps {
  open: boolean;
  onClose: () => void;
  activeProject: Project | null;
  activeEnv: Environment | null;
  sectionLabel: string;
  scopedEnvsCount: number;
  scopedTests: TestRun[];
  openFindingsCount: number;
  onNavigate: (section: string) => void;
}

export function ContextInspectorPanel({
  open,
  onClose,
  activeProject,
  activeEnv,
  sectionLabel,
  scopedEnvsCount,
  scopedTests,
  openFindingsCount,
  onNavigate,
}: ContextInspectorProps) {
  if (!open) return null;

  const latestTest = scopedTests[0] ?? null;
  const verificationBadge =
    latestTest === null
      ? { label: "NOT_RUN", cls: "badge-amber" }
      : latestTest.status === "PASSED"
        ? { label: "VERIFIED", cls: "badge-emerald" }
        : { label: "FAILED", cls: "badge-rose" };

  return (
    <aside className="context-inspector" aria-label="Context Inspector">
      <div className="inspector-header">
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <Info size={15} color="var(--accent)" />
          <strong style={{ fontSize: 13 }}>Context Inspector</strong>
        </div>
        <button
          type="button"
          className="btn btn-sm"
          onClick={onClose}
          aria-label="Close context inspector"
        >
          <X size={13} />
        </button>
      </div>

      <div className="inspector-body">
        <div className="inspector-card">
          <div className="inspector-label">Active Surface</div>
          <div style={{ fontSize: 14, fontWeight: 600 }}>{sectionLabel}</div>
          <div style={{ marginTop: 6, display: "flex", alignItems: "center", gap: 6 }}>
            <span className={`badge ${verificationBadge.cls}`}>
              Evidence: {verificationBadge.label}
            </span>
          </div>
        </div>

        <div className="inspector-card">
          <div className="inspector-label">Project Scope</div>
          {activeProject ? (
            <div className="inspector-kv-list">
              <div className="inspector-kv">
                <span>Name</span>
                <strong>{activeProject.name}</strong>
              </div>
              <div className="inspector-kv">
                <span>Slug</span>
                <code>{activeProject.slug}</code>
              </div>
              <div className="inspector-kv">
                <span>Owner Team</span>
                <span>{activeProject.owner_team || "Unassigned"}</span>
              </div>
              <div className="inspector-kv">
                <span>Environments</span>
                <code>{scopedEnvsCount}</code>
              </div>
              <div className="inspector-kv">
                <span>Open Findings</span>
                <code>{openFindingsCount}</code>
              </div>
            </div>
          ) : (
            <div style={{ fontSize: 12, color: "var(--text-muted)", lineHeight: 1.5 }}>
              All workspace projects in scope. Select a project in the top bar to inspect
              project-specific provenance, environments, and verification evidence.
            </div>
          )}
        </div>

        {activeEnv && (
          <div className="inspector-card">
            <div className="inspector-label">Selected Environment</div>
            <div className="inspector-kv-list">
              <div className="inspector-kv">
                <span>Name</span>
                <strong>{activeEnv.name}</strong>
              </div>
              <div className="inspector-kv">
                <span>Type</span>
                <code>{activeEnv.env_type}</code>
              </div>
              <div className="inspector-kv">
                <span>Lifecycle</span>
                <span className={`badge ${activeEnv.state === "READY" ? "badge-emerald" : "badge-sky"}`}>
                  {activeEnv.state}
                </span>
              </div>
            </div>
          </div>
        )}

        <div className="inspector-card">
          <div className="inspector-label">Quick Navigation</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 6 }}>
            <button
              type="button"
              className="btn btn-sm"
              style={{ justifyContent: "flex-start" }}
              onClick={() => onNavigate("environments")}
            >
              <FileCode2 size={13} /> Open PoC Lab &amp; Tests
            </button>
            <button
              type="button"
              className="btn btn-sm"
              style={{ justifyContent: "flex-start" }}
              onClick={() => onNavigate("intelligence-library")}
            >
              <GitCommit size={13} /> Open Capability Provenance
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
}

export interface BottomActivityDrawerProps {
  open: boolean;
  activeTab: ShellActivityTab;
  onToggle: () => void;
  onTabChange: (tab: ShellActivityTab) => void;
  connectionState: "connecting" | "connected" | "degraded" | "offline";
  onReconnect: () => void;
  auditEvents: AuditEvent[];
  testRuns: TestRun[];
  simulations: SimulationRun[];
  notice: string | null;
  error: string | null;
  onNavigate: (section: string) => void;
}

const ACTIVITY_TABS: { id: ShellActivityTab; label: string; icon: typeof Activity }[] = [
  { id: "activity", label: "Activity", icon: Activity },
  { id: "tasks", label: "Tasks", icon: ListTodo },
  { id: "logs", label: "Logs", icon: Terminal },
  { id: "changes", label: "Changes", icon: GitCommit },
  { id: "notifications", label: "Notifications", icon: Bell },
];

export function BottomActivityDrawer({
  open,
  activeTab,
  onToggle,
  onTabChange,
  connectionState,
  onReconnect,
  auditEvents,
  testRuns,
  simulations,
  notice,
  error,
  onNavigate,
}: BottomActivityDrawerProps) {
  const isStale = connectionState === "degraded" || connectionState === "offline";

  const renderRows = () => {
    if (activeTab === "tasks") {
      const items = [
        ...testRuns.slice(0, 8).map((t) => ({
          id: t.id,
          ts: t.created_at,
          actor: "poc-lab-runner",
          status: t.status,
          summary: `${t.category} tests (${t.suite}): ${t.passed_count} passed, ${t.failed_count} failed`,
          target: "environments",
        })),
        ...simulations.slice(0, 5).map((s) => ({
          id: s.id,
          ts: s.created_at,
          actor: "chaos-engine",
          status: s.status,
          summary: `Simulation ${s.scenario} (${s.fault_type}) — resilience ${s.resilience_score}`,
          target: "simulations",
        })),
      ];
      if (items.length === 0) {
        return <div className="activity-empty">No real task runs recorded for the current scope.</div>;
      }
      return items.map((item) => (
        <div key={item.id} className="activity-row">
          <code className="activity-ts">{item.ts.slice(0, 19).replace("T", " ")}</code>
          <span className={`badge ${item.status === "PASSED" || item.status === "COMPLETED" ? "badge-emerald" : "badge-amber"}`}>
            {item.status}
          </span>
          <span className="activity-summary">{item.summary}</span>
          <span className="activity-actor">{item.actor}</span>
          <button type="button" className="btn btn-sm" onClick={() => onNavigate(item.target)}>
            Open
          </button>
        </div>
      ));
    }

    if (activeTab === "notifications") {
      const notes: { id: string; status: string; summary: string }[] = [];
      if (error) notes.push({ id: "err-live", status: "ERROR", summary: error });
      if (notice) notes.push({ id: "notice-live", status: "INFO", summary: notice });
      if (isStale) {
        notes.push({
          id: "conn-stale",
          status: connectionState.toUpperCase(),
          summary: "Control plane telemetry is stale or disconnected. Reconnect to refresh.",
        });
      }
      if (notes.length === 0) {
        return <div className="activity-empty">No active notifications.</div>;
      }
      return notes.map((n) => (
        <div key={n.id} className="activity-row">
          <span className={`badge ${n.status === "ERROR" ? "badge-rose" : "badge-sky"}`}>{n.status}</span>
          <span className="activity-summary">{n.summary}</span>
        </div>
      ));
    }

    const filteredAudit = auditEvents.filter((ev) => {
      if (activeTab === "logs") return true;
      if (activeTab === "changes") {
        return /create|update|delete|transition|mode|provision/i.test(ev.action);
      }
      return true;
    });

    if (filteredAudit.length === 0) {
      return (
        <div className="activity-empty">
          No real {activeTab} events recorded yet. Actions taken in ENVIOR appear here with timestamps.
        </div>
      );
    }

    return filteredAudit.slice(0, 15).map((ev) => (
      <div key={ev.id} className="activity-row">
        <code className="activity-ts">{ev.created_at.slice(0, 19).replace("T", " ")}</code>
        <span className="badge badge-sky">{ev.resource_type}</span>
        <span className="activity-summary">
          {ev.action} — <code>{ev.resource_id}</code>
        </span>
        <span className="activity-actor">{ev.actor}</span>
        <button type="button" className="btn btn-sm" onClick={() => onNavigate("observability")}>
          Inspect
        </button>
      </div>
    ));
  };

  return (
    <section
      className={`bottom-activity-drawer ${open ? "open" : "collapsed"}`}
      aria-label="Workspace Activity Drawer"
    >
      <div className="bottom-activity-bar">
        <div className="activity-tabs" role="tablist" aria-label="Activity sections">
          {ACTIVITY_TABS.map((t) => {
            const Icon = t.icon;
            const isActive = open && activeTab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                className={`activity-tab ${isActive ? "active" : ""}`}
                onClick={() => {
                  onTabChange(t.id);
                  if (!open) onToggle();
                }}
              >
                <Icon size={13} />
                {t.label}
              </button>
            );
          })}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {isStale && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={onReconnect}
              title="Telemetry is stale; click to reconnect"
            >
              <AlertTriangle size={12} color="var(--amber)" />
              <RefreshCw size={12} /> Reconnect ({connectionState})
            </button>
          )}
          <button
            type="button"
            className="btn btn-sm"
            onClick={onToggle}
            aria-label={open ? "Collapse activity drawer" : "Expand activity drawer"}
          >
            {open ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
            {open ? "Hide" : "Show"}
          </button>
        </div>
      </div>

      {open && <div className="bottom-activity-body">{renderRows()}</div>}
    </section>
  );
}
