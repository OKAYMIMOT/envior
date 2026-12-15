import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  Cpu,
  Database,
  FlaskConical,
  GitBranch,
  HardDrive,
  HeartPulse,
  History,
  Layers,
  RefreshCw,
  Trash2,
} from "lucide-react";
import {
  fetchModelObservatorySnapshot,
  unloadIdleLocalModels,
  type ModelObservatoryPanelStatus,
  type ModelObservatorySnapshot,
} from "../api/client";

type ObservatoryTab =
  | "all"
  | "registry"
  | "profiles"
  | "benchmarks"
  | "sessions"
  | "hardware"
  | "routing"
  | "agents"
  | "history"
  | "learning"
  | "health";

const STATUS_COLORS: Record<ModelObservatoryPanelStatus | "stale", { bg: string; fg: string; label: string }> = {
  qualified: { bg: "rgba(16, 185, 129, 0.16)", fg: "var(--emerald)", label: "Qualified" },
  healthy: { bg: "rgba(16, 185, 129, 0.14)", fg: "var(--emerald)", label: "Healthy" },
  experimental: { bg: "rgba(6, 182, 212, 0.14)", fg: "var(--sky)", label: "Experimental" },
  empty: { bg: "rgba(107, 114, 128, 0.16)", fg: "var(--text-secondary)", label: "Empty" },
  degraded: { bg: "rgba(217, 119, 6, 0.16)", fg: "var(--amber)", label: "Degraded" },
  stale: { bg: "rgba(217, 119, 6, 0.18)", fg: "var(--amber)", label: "Stale" },
  error: { bg: "rgba(244, 63, 94, 0.16)", fg: "var(--rose)", label: "Error" },
};

function PanelStateBadge({ status }: { status: ModelObservatoryPanelStatus | "stale" }) {
  const cfg = STATUS_COLORS[status] ?? STATUS_COLORS.empty;
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        padding: "2px 8px",
        borderRadius: 999,
        fontSize: 11,
        fontWeight: 600,
        background: cfg.bg,
        color: cfg.fg,
        textTransform: "uppercase",
        letterSpacing: "0.04em",
      }}
    >
      {cfg.label}
    </span>
  );
}

function PanelCard({
  title,
  subtitle,
  icon,
  status,
  error,
  children,
}: {
  title: string;
  subtitle: string;
  icon: React.ReactNode;
  status: ModelObservatoryPanelStatus;
  error?: string | null;
  children: React.ReactNode;
}) {
  return (
    <section
      style={{
        background: "var(--bg-surface)",
        border: "1px solid var(--border-subtle)",
        borderRadius: 12,
        padding: 16,
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <div style={{ color: "var(--sky)", display: "flex", alignItems: "center" }}>{icon}</div>
          <div>
            <h3 style={{ margin: 0, fontSize: 14, fontWeight: 600, color: "var(--text-primary)" }}>{title}</h3>
            <p style={{ margin: "2px 0 0", fontSize: 12, color: "var(--text-secondary)" }}>{subtitle}</p>
          </div>
        </div>
        <PanelStateBadge status={status} />
      </div>
      {error ? (
        <div
          style={{
            padding: "8px 10px",
            borderRadius: 8,
            background: "rgba(244, 63, 94, 0.12)",
            color: "var(--rose)",
            fontSize: 12,
            fontFamily: "var(--font-mono, monospace)",
          }}
        >
          {error}
        </div>
      ) : null}
      <div>{children}</div>
    </section>
  );
}

function EmptyNote({ message }: { message: string }) {
  return (
    <div
      style={{
        padding: "12px 14px",
        borderRadius: 8,
        border: "1px dashed var(--border-subtle)",
        color: "var(--text-secondary)",
        fontSize: 12,
      }}
    >
      {message}
    </div>
  );
}

export function ModelObservatoryView() {
  const [snapshot, setSnapshot] = useState<ModelObservatorySnapshot | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [lastLoadedMs, setLastLoadedMs] = useState<number | null>(null);
  const [isStale, setIsStale] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<ObservatoryTab>("all");
  const [actionMessage, setActionMessage] = useState<string | null>(null);
  const [unloading, setUnloading] = useState<boolean>(false);

  const loadSnapshot = useCallback(async () => {
    try {
      setError(null);
      const data = await fetchModelObservatorySnapshot();
      setSnapshot(data);
      setLastLoadedMs(Date.now());
      setIsStale(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Model Observatory snapshot.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSnapshot();
    const pollId = setInterval(() => void loadSnapshot(), 15000);
    return () => clearInterval(pollId);
  }, [loadSnapshot]);

  useEffect(() => {
    const staleTimer = setInterval(() => {
      if (lastLoadedMs && Date.now() - lastLoadedMs > 30000) {
        setIsStale(true);
      }
    }, 5000);
    return () => clearInterval(staleTimer);
  }, [lastLoadedMs]);

  async function handleUnloadIdle() {
    setUnloading(true);
    setActionMessage(null);
    try {
      const res = await unloadIdleLocalModels();
      setActionMessage(`Unload idle executed at ${res.executed_at}.`);
      await loadSnapshot();
    } catch (err) {
      setActionMessage(err instanceof Error ? err.message : "Failed to unload idle models.");
    } finally {
      setUnloading(false);
    }
  }

  const tabs: Array<{ id: ObservatoryTab; label: string }> = [
    { id: "all", label: "All 10 Panels" },
    { id: "registry", label: "Model Registry" },
    { id: "profiles", label: "Specialist Profiles" },
    { id: "benchmarks", label: "Benchmarks" },
    { id: "sessions", label: "Active Sessions" },
    { id: "hardware", label: "Hardware" },
    { id: "routing", label: "Routing" },
    { id: "agents", label: "Agent Bindings" },
    { id: "history", label: "Execution History" },
    { id: "learning", label: "Learning" },
    { id: "health", label: "Runtime Health" },
  ];

  const show = (tab: ObservatoryTab) => activeTab === "all" || activeTab === tab;
  const panels = snapshot?.panels;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Header */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 12,
          padding: 16,
          background: "var(--bg-surface)",
          border: "1px solid var(--border-subtle)",
          borderRadius: 12,
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Cpu size={18} style={{ color: "var(--sky)" }} />
            <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700, color: "var(--text-primary)" }}>
              Model Observatory
            </h2>
            {snapshot ? (
              <PanelStateBadge status={isStale ? "stale" : snapshot.overall_status} />
            ) : null}
          </div>
          <p style={{ margin: "4px 0 0", fontSize: 12, color: "var(--text-secondary)" }}>
            Live Qwen specialist fleet telemetry, hardware headroom, routing policies, and evaluation evidence.
            {snapshot?.fetched_at ? ` Last updated: ${snapshot.fetched_at}` : ""}
          </p>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <button
            type="button"
            onClick={() => void handleUnloadIdle()}
            disabled={unloading}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              padding: "8px 12px",
              borderRadius: 8,
              border: "1px solid var(--border-strong)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              fontSize: 12,
              fontWeight: 600,
              cursor: unloading ? "not-allowed" : "pointer",
            }}
          >
            <Trash2 size={14} />
            {unloading ? "Unloading..." : "Unload Idle Models"}
          </button>
          <button
            type="button"
            onClick={() => void loadSnapshot()}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              padding: "8px 12px",
              borderRadius: 8,
              border: "none",
              background: "var(--accent)",
              color: "#ffffff",
              fontSize: 12,
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            <RefreshCw size={14} />
            Refresh
          </button>
        </div>
      </div>

      {actionMessage ? (
        <div
          style={{
            padding: "10px 14px",
            borderRadius: 8,
            background: "var(--bg-elevated)",
            border: "1px solid var(--border-subtle)",
            color: "var(--text-primary)",
            fontSize: 12,
          }}
        >
          {actionMessage}
        </div>
      ) : null}

      {/* Tab filter bar */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {tabs.map((tab) => {
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              style={{
                padding: "6px 10px",
                borderRadius: 8,
                border: active ? "1px solid var(--accent)" : "1px solid var(--border-subtle)",
                background: active ? "var(--accent)" : "var(--bg-surface)",
                color: active ? "#ffffff" : "var(--text-secondary)",
                fontSize: 12,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* Loading / Error global states */}
      {loading && !snapshot ? (
        <div
          style={{
            padding: 24,
            borderRadius: 12,
            background: "var(--bg-surface)",
            border: "1px solid var(--border-subtle)",
            color: "var(--text-secondary)",
            fontSize: 13,
          }}
        >
          Loading live Model Observatory snapshot from control plane...
        </div>
      ) : null}

      {error ? (
        <div
          style={{
            padding: 16,
            borderRadius: 12,
            background: "rgba(244, 63, 94, 0.12)",
            border: "1px solid var(--rose)",
            color: "var(--rose)",
            display: "flex",
            alignItems: "center",
            gap: 10,
            fontSize: 13,
          }}
        >
          <AlertTriangle size={16} />
          <span>{error}</span>
        </div>
      ) : null}

      {panels ? (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(360px, 1fr))", gap: 16 }}>
          {/* 1. Model Registry */}
          {show("registry") ? (
            <PanelCard
              title="1. Model Registry"
              subtitle={`${panels.model_registry.total} registered (${panels.model_registry.available_count} runtime-available)`}
              icon={<Database size={16} />}
              status={panels.model_registry.status}
              error={panels.model_registry.error}
            >
              {panels.model_registry.items.length === 0 ? (
                <EmptyNote message="No Qwen models registered yet." />
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {panels.model_registry.items.slice(0, 8).map((m, idx) => (
                    <div
                      key={String(m.model_id ?? idx)}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--bg-elevated)",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        fontSize: 12,
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
                          {String(m.model_id ?? "unknown")}
                        </div>
                        <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>
                          {String(m.quantization ?? "n/a")} · {String(m.tier ?? "n/a")} · ctx{" "}
                          {String(m.context_capacity ?? "n/a")}
                        </div>
                      </div>
                      <PanelStateBadge status={m.runtime_available ? "qualified" : "degraded"} />
                    </div>
                  ))}
                </div>
              )}
            </PanelCard>
          ) : null}

          {/* 2. Specialist Profiles */}
          {show("profiles") ? (
            <PanelCard
              title="2. Specialist Profiles"
              subtitle={`${panels.specialist_profiles.total} specialist profiles tracked`}
              icon={<Layers size={16} />}
              status={panels.specialist_profiles.status}
              error={panels.specialist_profiles.error}
            >
              {panels.specialist_profiles.items.length === 0 ? (
                <EmptyNote message="No specialist profiles registered yet." />
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {panels.specialist_profiles.items.map((p, idx) => (
                    <div
                      key={String(p.profile_id ?? idx)}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--bg-elevated)",
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        fontSize: 12,
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
                          {String(p.name ?? p.profile_id)}
                        </div>
                        <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>
                          Tasks: {String(p.task_count ?? 0)} · Bound agents:{" "}
                          {Array.isArray(p.bound_agents) ? p.bound_agents.length : 0}
                        </div>
                      </div>
                      <PanelStateBadge
                        status={(p.status as ModelObservatoryPanelStatus) || "experimental"}
                      />
                    </div>
                  ))}
                </div>
              )}
            </PanelCard>
          ) : null}

          {/* 3. Model Benchmarks */}
          {show("benchmarks") ? (
            <PanelCard
              title="3. Model Benchmarks"
              subtitle={`${panels.benchmarks.total_runs} benchmark & independent eval runs`}
              icon={<FlaskConical size={16} />}
              status={panels.benchmarks.status}
              error={panels.benchmarks.error}
            >
              {panels.benchmarks.total_runs === 0 ? (
                <EmptyNote message="No benchmark or independent evaluation runs recorded yet." />
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12 }}>
                  <div style={{ color: "var(--text-secondary)" }}>
                    Local benchmark runs: <strong>{panels.benchmarks.local_benchmark_runs.length}</strong> ·
                    Independent eval runs: <strong>{panels.benchmarks.independent_eval_runs.length}</strong>
                  </div>
                  {panels.benchmarks.independent_eval_runs.slice(0, 5).map((r, idx) => (
                    <div
                      key={String(r.run_id ?? idx)}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--bg-elevated)",
                        display: "flex",
                        justifyContent: "space-between",
                      }}
                    >
                      <span>
                        {String(r.model_id ?? "model")} ({String(r.profile_id ?? "profile")})
                      </span>
                      <span style={{ color: r.passed ? "var(--emerald)" : "var(--rose)", fontWeight: 600 }}>
                        {r.passed ? "PASS" : "FAIL"}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </PanelCard>
          ) : null}

          {/* 4. Active Sessions */}
          {show("sessions") ? (
            <PanelCard
              title="4. Active Sessions"
              subtitle={`${panels.active_sessions.active_sessions} active / ${panels.active_sessions.total_sessions} total sessions`}
              icon={<Activity size={16} />}
              status={panels.active_sessions.status}
              error={panels.active_sessions.error}
            >
              {panels.active_sessions.sessions.length === 0 ? (
                <EmptyNote message="No resident model sessions loaded." />
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {panels.active_sessions.sessions.slice(0, 6).map((s, idx) => (
                    <div
                      key={String(s.session_id ?? idx)}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--bg-elevated)",
                        display: "flex",
                        justifyContent: "space-between",
                        fontSize: 12,
                      }}
                    >
                      <span>{String(s.model_id ?? s.session_id)}</span>
                      <span style={{ color: "var(--text-secondary)" }}>{String(s.state ?? "unknown")}</span>
                    </div>
                  ))}
                </div>
              )}
            </PanelCard>
          ) : null}

          {/* 5. Hardware Monitor */}
          {show("hardware") ? (
            <PanelCard
              title="5. Hardware Monitor"
              subtitle="Live RAM, memory pressure, and scheduler headroom"
              icon={<HardDrive size={16} />}
              status={panels.hardware_monitor.status}
              error={panels.hardware_monitor.error}
            >
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, fontSize: 12 }}>
                <div style={{ padding: 10, borderRadius: 8, background: "var(--bg-elevated)" }}>
                  <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>Available RAM</div>
                  <div style={{ fontWeight: 700, color: "var(--text-primary)", fontSize: 15 }}>
                    {String(panels.hardware_monitor.snapshot.available_ram_gb ?? "n/a")} GB
                  </div>
                </div>
                <div style={{ padding: 10, borderRadius: 8, background: "var(--bg-elevated)" }}>
                  <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>Total RAM</div>
                  <div style={{ fontWeight: 700, color: "var(--text-primary)", fontSize: 15 }}>
                    {String(panels.hardware_monitor.snapshot.total_ram_gb ?? "n/a")} GB
                  </div>
                </div>
                <div style={{ padding: 10, borderRadius: 8, background: "var(--bg-elevated)" }}>
                  <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>Memory Pressure</div>
                  <div style={{ fontWeight: 700, color: "var(--text-primary)" }}>
                    {String(panels.hardware_monitor.snapshot.memory_pressure ?? "normal")}
                  </div>
                </div>
                <div style={{ padding: 10, borderRadius: 8, background: "var(--bg-elevated)" }}>
                  <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>Headroom Min</div>
                  <div style={{ fontWeight: 700, color: "var(--text-primary)" }}>
                    {String(panels.hardware_monitor.headroom.min_free_ram_gb ?? "n/a")} GB
                  </div>
                </div>
              </div>
            </PanelCard>
          ) : null}

          {/* 6. Routing Inspector */}
          {show("routing") ? (
            <PanelCard
              title="6. Routing Inspector"
              subtitle={`Active policy & ${panels.routing_inspector.recommendations.length} recommendations`}
              icon={<GitBranch size={16} />}
              status={panels.routing_inspector.status}
              error={panels.routing_inspector.error}
            >
              {panels.routing_inspector.active_policy ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12 }}>
                  <div style={{ padding: 10, borderRadius: 8, background: "var(--bg-elevated)" }}>
                    <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>Active Policy Version</div>
                    <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
                      {String(panels.routing_inspector.active_policy.version_id ?? "default")}
                    </div>
                  </div>
                  <div style={{ color: "var(--text-secondary)" }}>
                    Policy history versions: <strong>{panels.routing_inspector.policy_history.length}</strong> ·
                    Recommendations: <strong>{panels.routing_inspector.recommendations.length}</strong>
                  </div>
                </div>
              ) : (
                <EmptyNote message="No active routing policy recorded." />
              )}
            </PanelCard>
          ) : null}

          {/* 7. Agent Assignments */}
          {show("agents") ? (
            <PanelCard
              title="7. Agent Assignments"
              subtitle={`${panels.agent_assignments.total} agent-to-specialist bindings`}
              icon={<Bot size={16} />}
              status={panels.agent_assignments.status}
              error={panels.agent_assignments.error}
            >
              {panels.agent_assignments.bindings.length === 0 ? (
                <EmptyNote message="No agent-to-specialist bindings configured." />
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {panels.agent_assignments.bindings.slice(0, 6).map((b, idx) => (
                    <div
                      key={String(b.agent_id ?? idx)}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--bg-elevated)",
                        display: "flex",
                        justifyContent: "space-between",
                        fontSize: 12,
                      }}
                    >
                      <span style={{ fontWeight: 600 }}>{String(b.agent_id ?? "agent")}</span>
                      <span style={{ color: "var(--sky)" }}>
                        {String(b.default_profile_id ?? b.specialist_profile ?? "unassigned")}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </PanelCard>
          ) : null}

          {/* 8. Execution History */}
          {show("history") ? (
            <PanelCard
              title="8. Execution History"
              subtitle={`${panels.execution_history.total} recent traces & evaluation outcomes`}
              icon={<History size={16} />}
              status={panels.execution_history.status}
              error={panels.execution_history.error}
            >
              {panels.execution_history.items.length === 0 ? (
                <EmptyNote message="No specialist execution traces recorded yet." />
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  {panels.execution_history.items.slice(0, 6).map((item, idx) => (
                    <div
                      key={String(item.id ?? idx)}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--bg-elevated)",
                        fontSize: 12,
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between" }}>
                        <span style={{ fontWeight: 600 }}>{String(item.kind ?? "event")}</span>
                        <span style={{ color: "var(--text-secondary)" }}>{String(item.status ?? "")}</span>
                      </div>
                      <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>
                        {String(item.profile_id ?? "n/a")} → {String(item.model_id ?? "n/a")}
                        {item.fallback_used ? " (fallback)" : ""}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </PanelCard>
          ) : null}

          {/* 9. Learning Experiments */}
          {show("learning") ? (
            <PanelCard
              title="9. Learning Experiments"
              subtitle={`${panels.learning_experiments.total_experiments} canary / routing experiments`}
              icon={<FlaskConical size={16} />}
              status={panels.learning_experiments.status}
              error={panels.learning_experiments.error}
            >
              {panels.learning_experiments.experiments.length === 0 ? (
                <EmptyNote message="No routing learning experiments active yet." />
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  {panels.learning_experiments.experiments.slice(0, 5).map((exp, idx) => (
                    <div
                      key={String(exp.experiment_id ?? idx)}
                      style={{
                        padding: "8px 10px",
                        borderRadius: 8,
                        background: "var(--bg-elevated)",
                        display: "flex",
                        justifyContent: "space-between",
                        fontSize: 12,
                      }}
                    >
                      <span>{String(exp.experiment_id ?? "exp")}</span>
                      <span style={{ color: "var(--sky)" }}>{String(exp.status ?? "proposed")}</span>
                    </div>
                  ))}
                </div>
              )}
            </PanelCard>
          ) : null}

          {/* 10. Runtime Health */}
          {show("health") ? (
            <PanelCard
              title="10. Runtime Health"
              subtitle={panels.runtime_health.healthy ? "Local Qwen runtime reachable" : "Local Qwen runtime degraded"}
              icon={<HeartPulse size={16} />}
              status={panels.runtime_health.status}
              error={panels.runtime_health.error}
            >
              <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12 }}>
                <div style={{ padding: 10, borderRadius: 8, background: "var(--bg-elevated)" }}>
                  <div style={{ color: "var(--text-secondary)", fontSize: 11 }}>Backend Provider</div>
                  <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
                    {String(panels.runtime_health.config.backend ?? "ollama")} (
                    {String(panels.runtime_health.config.base_url ?? "http://localhost:11434")})
                  </div>
                </div>
                <div style={{ color: "var(--text-secondary)" }}>
                  Healthy: <strong>{panels.runtime_health.healthy ? "Yes" : "No"}</strong>
                </div>
              </div>
            </PanelCard>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
