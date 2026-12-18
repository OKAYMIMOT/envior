import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FolderKanban,
  Layers,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { API_BASE } from "../api/client";

export type VerificationRollupStatus = "PASS" | "FAIL" | "PARTIAL" | "NOT_RUN";

export type ProjectWorkspaceTab =
  | "overview"
  | "requirements"
  | "blueprint"
  | "workshop"
  | "preview"
  | "verification"
  | "history"
  | "settings";

export interface VerificationSummary {
  passed: number;
  failed: number;
  not_run: number;
  unverified: number;
  overall_status: VerificationRollupStatus;
}

export interface ProgressCalculation {
  completed_units: number;
  total_units: number;
  percent: number | null;
  formula_explanation: string;
  source: string;
}

export interface SuggestedNextAction {
  action_id: string;
  project_id: string;
  title: string;
  rationale: string;
  evidence_ref: string;
  priority: "critical" | "high" | "medium" | "low";
  target_tab: ProjectWorkspaceTab;
  supported: boolean;
  disabled_reason: string | null;
}

export interface PortfolioProjectCard {
  project_id: string;
  name: string;
  slug: string;
  description: string;
  lifecycle_state: string;
  health_status: string;
  active_runs_count: number;
  open_blockers_count: number;
  pending_approvals_count: number;
  verification: VerificationSummary;
  progress: ProgressCalculation;
  last_activity_at: string;
  next_recommended_action: SuggestedNextAction | null;
  workspace_route: string;
  is_simulated: boolean;
}

export interface SystemNotice {
  notice_id: string;
  severity: "info" | "warning" | "error";
  title: string;
  message: string;
  source: string;
  created_at: string;
  dismissible: boolean;
}

export interface RecentDecisionItem {
  decision_id: string;
  project_id: string;
  title: string;
  outcome: string;
  actor: string;
  decided_at: string;
  evidence_ref: string;
}

export interface HomePortfolioSnapshot {
  projects: PortfolioProjectCard[];
  total_projects: number;
  active_runs_count: number;
  open_blockers_count: number;
  pending_approvals_count: number;
  suggested_next_actions: SuggestedNextAction[];
  system_notices: SystemNotice[];
  recent_decisions: RecentDecisionItem[];
  has_simulated_data: boolean;
  generated_at: string;
}

export interface ProjectWorkspaceTabSpec {
  tab: ProjectWorkspaceTab;
  label: string;
  description: string;
  available: boolean;
  unavailable_reason: string | null;
  badge_count: number;
  badge_tone: string;
  min_mode: string;
  canonical_route: string;
}

export interface ProjectWorkspaceShellSnapshot {
  project_id: string;
  name: string;
  purpose: string;
  lifecycle_state: string;
  current_version: string;
  active_tab: ProjectWorkspaceTab;
  tabs: ProjectWorkspaceTabSpec[];
  brief_summary: string;
  success_criteria: string[];
  progress: ProgressCalculation;
  active_blockers_count: number;
  pending_approvals_count: number;
  build_status: string;
  verification: VerificationSummary;
  recent_activity_count: number;
  next_recommended_action: SuggestedNextAction | null;
  experience_mode: string;
  canonical_event_count: number;
  is_simulated: boolean;
  generated_at: string;
}

function verificationBadgeStyle(status: VerificationRollupStatus): React.CSSProperties {
  if (status === "PASS") {
    return {
      color: "var(--emerald)",
      borderColor: "var(--emerald)",
      background: "rgba(16, 185, 129, 0.12)",
    };
  }
  if (status === "FAIL") {
    return {
      color: "var(--rose)",
      borderColor: "var(--rose)",
      background: "rgba(244, 63, 94, 0.12)",
    };
  }
  return {
    color: "var(--amber)",
    borderColor: "var(--amber)",
    background: "rgba(217, 119, 6, 0.12)",
  };
}

interface HomePortfolioPanelProps {
  onSelectProject: (projectId: string, tab?: ProjectWorkspaceTab) => void;
}

export function HomePortfolioPanel({ onSelectProject }: HomePortfolioPanelProps) {
  const [snapshot, setSnapshot] = useState<HomePortfolioSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadPortfolio = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/home-portfolio`);
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      setSnapshot((await res.json()) as HomePortfolioSnapshot);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load portfolio");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPortfolio();
  }, [loadPortfolio]);

  return (
    <section
      aria-label="Home Portfolio Overview"
      style={{
        display: "flex",
        flexDirection: "column",
        gap: 16,
        color: "var(--text-primary)",
      }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 12,
        }}
      >
        <div>
          <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>Home / Portfolio</h2>
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--text-secondary)" }}>
            Canonical project portfolio, active runs, blockers, and evidence-backed next actions.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadPortfolio()}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "6px 12px",
            borderRadius: 8,
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-surface)",
            color: "var(--text-primary)",
            fontSize: 12,
            cursor: "pointer",
          }}
        >
          <RefreshCw size={13} />
          Refresh
        </button>
      </div>

      {error && (
        <div
          role="alert"
          style={{
            padding: 12,
            borderRadius: 10,
            border: "1px solid var(--rose)",
            background: "var(--bg-surface)",
            color: "var(--rose)",
            fontSize: 12,
          }}
        >
          Failed to load portfolio: {error}
        </div>
      )}

      {loading && !snapshot ? (
        <div
          style={{
            padding: 18,
            borderRadius: 12,
            border: "1px solid var(--border-subtle)",
            background: "var(--bg-surface)",
            color: "var(--text-secondary)",
            fontSize: 13,
          }}
        >
          Loading canonical portfolio state...
        </div>
      ) : snapshot ? (
        <>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: 12,
            }}
          >
            <div style={{ padding: 14, borderRadius: 10, background: "var(--bg-surface)", border: "1px solid var(--border-subtle)" }}>
              <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>Projects</div>
              <div style={{ fontSize: 22, fontWeight: 700, fontFamily: "var(--font-mono, monospace)" }}>
                {snapshot.total_projects}
              </div>
            </div>
            <div style={{ padding: 14, borderRadius: 10, background: "var(--bg-surface)", border: "1px solid var(--border-subtle)" }}>
              <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>Active Runs</div>
              <div style={{ fontSize: 22, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: "var(--sky)" }}>
                {snapshot.active_runs_count}
              </div>
            </div>
            <div style={{ padding: 14, borderRadius: 10, background: "var(--bg-surface)", border: "1px solid var(--border-subtle)" }}>
              <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>Open Blockers</div>
              <div style={{ fontSize: 22, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: snapshot.open_blockers_count > 0 ? "var(--rose)" : "var(--text-primary)" }}>
                {snapshot.open_blockers_count}
              </div>
            </div>
            <div style={{ padding: 14, borderRadius: 10, background: "var(--bg-surface)", border: "1px solid var(--border-subtle)" }}>
              <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>Pending Approvals</div>
              <div style={{ fontSize: 22, fontWeight: 700, fontFamily: "var(--font-mono, monospace)", color: snapshot.pending_approvals_count > 0 ? "var(--amber)" : "var(--text-primary)" }}>
                {snapshot.pending_approvals_count}
              </div>
            </div>
          </div>

          {snapshot.system_notices.length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {snapshot.system_notices.map((notice) => (
                <div
                  key={notice.notice_id}
                  style={{
                    padding: "10px 14px",
                    borderRadius: 10,
                    border: "1px solid var(--border-subtle)",
                    background: "var(--bg-surface)",
                    display: "flex",
                    alignItems: "center",
                    gap: 10,
                    fontSize: 12,
                  }}
                >
                  <AlertTriangle size={14} color="var(--amber)" />
                  <div>
                    <strong>{notice.title}</strong> — <span style={{ color: "var(--text-secondary)" }}>{notice.message}</span>
                  </div>
                </div>
              ))}
            </div>
          )}

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
              gap: 14,
            }}
          >
            {snapshot.projects.map((proj) => (
              <div
                key={proj.project_id}
                style={{
                  padding: 16,
                  borderRadius: 12,
                  border: "1px solid var(--border-subtle)",
                  background: "var(--bg-surface)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 10,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <FolderKanban size={15} color="var(--accent)" />
                    <span style={{ fontWeight: 700, fontSize: 14 }}>{proj.name}</span>
                  </div>
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      padding: "2px 8px",
                      borderRadius: 999,
                      border: "1px solid",
                      ...verificationBadgeStyle(proj.verification.overall_status),
                    }}
                  >
                    {proj.verification.overall_status}
                  </span>
                </div>

                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  State: <strong style={{ color: "var(--text-primary)" }}>{proj.lifecycle_state}</strong> ·{" "}
                  Progress:{" "}
                  <span style={{ fontFamily: "var(--font-mono, monospace)" }}>
                    {proj.progress.percent === null ? "unreported" : `${proj.progress.percent}%`}
                  </span>
                </div>

                {proj.next_recommended_action && (
                  <div
                    style={{
                      padding: "8px 10px",
                      borderRadius: 8,
                      background: "var(--bg-elevated)",
                      fontSize: 12,
                    }}
                  >
                    <div style={{ fontWeight: 600 }}>{proj.next_recommended_action.title}</div>
                    <div style={{ color: "var(--text-secondary)", marginTop: 2 }}>
                      {proj.next_recommended_action.rationale}
                    </div>
                  </div>
                )}

                <div style={{ display: "flex", justifyContent: "flex-end", marginTop: "auto" }}>
                  <button
                    type="button"
                    onClick={() => onSelectProject(proj.project_id, "overview")}
                    style={{
                      padding: "6px 12px",
                      borderRadius: 8,
                      border: "1px solid var(--accent)",
                      background: "var(--accent)",
                      color: "#ffffff",
                      fontSize: 12,
                      fontWeight: 600,
                      cursor: "pointer",
                    }}
                  >
                    Open Workspace
                  </button>
                </div>
              </div>
            ))}
          </div>
        </>
      ) : null}
    </section>
  );
}

interface ProjectWorkspaceShellHeaderProps {
  projectId: string;
  experienceMode?: string;
  onTabChange?: (tab: ProjectWorkspaceTab) => void;
}

export function ProjectWorkspaceShellHeader({
  projectId,
  experienceMode = "guided",
  onTabChange,
}: ProjectWorkspaceShellHeaderProps) {
  const [shell, setShell] = useState<ProjectWorkspaceShellSnapshot | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadShell = useCallback(async () => {
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/projects/${encodeURIComponent(projectId)}/workspace-shell?mode=${encodeURIComponent(experienceMode)}`
      );
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      setShell((await res.json()) as ProjectWorkspaceShellSnapshot);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load project workspace shell");
    }
  }, [projectId, experienceMode]);

  useEffect(() => {
    void loadShell();
  }, [loadShell]);

  const handleSelectTab = async (tab: ProjectWorkspaceTab) => {
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/projects/${encodeURIComponent(projectId)}/workspace-shell/tab`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ active_tab: tab, experience_mode: experienceMode }),
        }
      );
      if (res.ok) {
        setShell((await res.json()) as ProjectWorkspaceShellSnapshot);
      }
    } finally {
      onTabChange?.(tab);
    }
  };

  if (error) {
    return (
      <div
        role="alert"
        style={{
          padding: 12,
          borderRadius: 10,
          border: "1px solid var(--rose)",
          background: "var(--bg-surface)",
          color: "var(--rose)",
          fontSize: 12,
        }}
      >
        Project Workspace Shell unavailable: {error}
      </div>
    );
  }

  if (!shell) {
    return null;
  }

  return (
    <header
      aria-label="Project Workspace Shell"
      style={{
        borderRadius: 12,
        border: "1px solid var(--border-subtle)",
        background: "var(--bg-surface)",
        padding: 16,
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Layers size={16} color="var(--accent)" />
          <div>
            <div style={{ fontSize: 16, fontWeight: 700, color: "var(--text-primary)" }}>{shell.name}</div>
            <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
              {shell.lifecycle_state} ·{" "}
              <span style={{ fontFamily: "var(--font-mono, monospace)" }}>{shell.current_version}</span> ·{" "}
              {shell.progress.formula_explanation}
            </div>
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 11 }}>
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 4,
              padding: "3px 9px",
              borderRadius: 999,
              border: "1px solid",
              fontWeight: 600,
              ...verificationBadgeStyle(shell.verification.overall_status),
            }}
          >
            {shell.verification.overall_status === "PASS" ? (
              <CheckCircle2 size={12} />
            ) : shell.verification.overall_status === "FAIL" ? (
              <ShieldAlert size={12} />
            ) : (
              <Clock size={12} />
            )}
            {shell.verification.overall_status} ({shell.verification.passed}P / {shell.verification.failed}F / {shell.verification.not_run}NR)
          </span>
        </div>
      </div>

      <nav aria-label="Project Workspace Tabs" style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {shell.tabs.map((item) => {
          const isActive = item.tab === shell.active_tab;
          return (
            <button
              key={item.tab}
              type="button"
              disabled={!item.available}
              title={item.unavailable_reason ?? item.description}
              onClick={() => void handleSelectTab(item.tab)}
              style={{
                padding: "6px 12px",
                borderRadius: 8,
                border: `1px solid ${isActive ? "var(--accent)" : "var(--border-subtle)"}`,
                background: isActive ? "var(--accent)" : "var(--bg-elevated)",
                color: isActive ? "#ffffff" : "var(--text-primary)",
                fontSize: 12,
                fontWeight: isActive ? 700 : 500,
                cursor: item.available ? "pointer" : "not-allowed",
                opacity: item.available ? 1 : 0.55,
              }}
            >
              {item.label}
              {item.badge_count > 0 ? ` (${item.badge_count})` : ""}
            </button>
          );
        })}
      </nav>
    </header>
  );
}
