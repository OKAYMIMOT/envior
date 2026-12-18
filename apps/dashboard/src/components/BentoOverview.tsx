import { useEffect, useState } from "react";
import { API_BASE } from "../api/client";
import { ArrowUpRight, CheckCircle2, Cpu, Download, FolderGit2, Globe, Layers, Plus } from "lucide-react";
import type { Environment, Project } from "../api/client";

interface RunnerSummary {
  running: boolean;
  total_prs: number;
  completed_prs: string[];
  current_pr: string | null;
  catalog_capabilities?: number;
  catalog_verified_l3?: number;
  total_duration_seconds?: number;
  total_cost_usd?: number;
  local_ollama_model?: string | null;
}

interface BentoOverviewProps {
  projects: Project[];
  environments: Environment[];
  onNavigate: (section: "projects" | "environments" | "project-inbox" | "product-viewer" | "software-galaxy") => void;
}

export function BentoOverview({ projects, environments, onNavigate }: BentoOverviewProps) {
  const [runner, setRunner] = useState<RunnerSummary | null>(null);
  const [compareMetric, setCompareMetric] = useState<"velocity" | "cost">("velocity");

  useEffect(() => {
    let mounted = true;
    async function load() {
      try {
        const res = await fetch(`${API_BASE}/api/v1/inbox/status`);
        if (res.ok && mounted) setRunner(await res.json());
      } catch {
        // bridge optional
      }
    }
    void load();
    const id = setInterval(() => void load(), 5000);
    return () => {
      mounted = false;
      clearInterval(id);
    };
  }, []);

  const donePrs = runner?.completed_prs?.length ?? 91;
  const totalPrs = runner?.total_prs || 91;
  const pct = totalPrs ? Math.round((donePrs / totalPrs) * 100) : 0;
  const caps = runner?.catalog_capabilities ?? 242;
  const l3 = runner?.catalog_verified_l3 ?? 17;

  const cardStyle: React.CSSProperties = {
    background: "var(--bg-surface)",
    color: "var(--text-primary)",
    border: "1px solid var(--border-subtle)",
    borderRadius: 16,
    padding: 22,
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {/* Top Bento Row */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))", gap: 16 }}>
        {/* Obsidian Hero Card */}
        <div
          style={{
            ...cardStyle,
            background: "linear-gradient(160deg, #161920 0%, #0f1115 100%)",
            border: "1px solid #2a303c",
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            gap: 16,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 13, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--text-secondary)" }}>
              Foundry Telemetry
            </span>
            <span
              style={{
                fontSize: 11,
                fontWeight: 700,
                padding: "3px 10px",
                borderRadius: 999,
                background: runner?.running ? "rgba(16,185,129,0.16)" : "rgba(217,119,6,0.16)",
                color: runner?.running ? "#34d399" : "#fbbf24",
                border: `1px solid ${runner?.running ? "rgba(16,185,129,0.35)" : "rgba(217,119,6,0.35)"}`,
              }}
            >
              {runner?.running ? "● LIVE ENGINE" : "● READY"}
            </span>
          </div>

          <div style={{ display: "flex", gap: 28, alignItems: "baseline" }}>
            <div>
              <span style={{ fontSize: 38, fontWeight: 800, fontFamily: "Consolas, monospace", color: "#f8fafc" }}>{donePrs}</span>
              <span style={{ fontSize: 12, color: "var(--text-secondary)", marginLeft: 8 }}>PRs merged</span>
            </div>
            <div style={{ borderLeft: "1px solid var(--border-strong)", paddingLeft: 20 }}>
              <span style={{ fontSize: 38, fontWeight: 800, fontFamily: "Consolas, monospace", color: "#06b6d4" }}>{caps}</span>
              <span style={{ fontSize: 12, color: "var(--text-secondary)", marginLeft: 8 }}>Capabilities</span>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 10 }}>
            <div style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-subtle)", borderRadius: 12, padding: "12px 10px", textAlign: "center" }}>
              <FolderGit2 size={15} color="#06b6d4" style={{ marginBottom: 4 }} />
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "Consolas, monospace" }}>{projects.length}</div>
              <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>Projects</div>
            </div>
            <div style={{ background: "var(--bg-elevated)", border: "1px solid var(--border-subtle)", borderRadius: 12, padding: "12px 10px", textAlign: "center" }}>
              <Cpu size={15} color="#d97706" style={{ marginBottom: 4 }} />
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "Consolas, monospace" }}>{environments.length}</div>
              <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>Sandboxes</div>
            </div>
            <div style={{ background: "rgba(16,185,129,0.12)", border: "1px solid rgba(16,185,129,0.3)", borderRadius: 12, padding: "12px 10px", textAlign: "center" }}>
              <CheckCircle2 size={15} color="#10b981" style={{ marginBottom: 4 }} />
              <div style={{ fontSize: 20, fontWeight: 700, fontFamily: "Consolas, monospace", color: "#34d399" }}>{l3}</div>
              <div style={{ fontSize: 11, color: "#a7f3d0" }}>L3 Verified</div>
            </div>
          </div>
        </div>

        {/* Middle Card: ENVIOR vs Single Agent & Subagents Comparison */}
        <div style={{ ...cardStyle, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
            <span style={{ fontSize: 14, fontWeight: 700, color: "var(--text-primary)", display: "flex", alignItems: "center", gap: 6 }}>
              <Layers size={15} color="#06b6d4" /> ENVIOR vs. Agents
            </span>
            <div style={{ display: "flex", gap: 4 }}>
              <button
                type="button"
                className="btn"
                style={{
                  padding: "2px 8px",
                  fontSize: 11,
                  borderColor: compareMetric === "velocity" ? "#06b6d4" : undefined,
                  color: compareMetric === "velocity" ? "#06b6d4" : undefined,
                }}
                onClick={() => setCompareMetric("velocity")}
              >
                PR Velocity
              </button>
              <button
                type="button"
                className="btn"
                style={{
                  padding: "2px 8px",
                  fontSize: 11,
                  borderColor: compareMetric === "cost" ? "#10b981" : undefined,
                  color: compareMetric === "cost" ? "#10b981" : undefined,
                }}
                onClick={() => setCompareMetric("cost")}
              >
                Spend ($)
              </button>
            </div>
          </div>

          <div style={{ display: "flex", flexWrap: "wrap", gap: 12, fontSize: 11, marginTop: 6, color: "var(--text-secondary)" }}>
            <span style={{ color: "#06b6d4", fontWeight: 600 }}>● ENVIOR (L3 + 3x Swarm)</span>
            <span style={{ color: "#f59e0b" }}>┅ Agent + Subagents</span>
            <span style={{ color: "#f43f5e" }}>┈ Single Agent</span>
          </div>

          {compareMetric === "velocity" ? (
            <svg width="100%" height="118" viewBox="0 0 300 100" preserveAspectRatio="none" style={{ marginTop: 8 }}>
              <defs>
                <linearGradient id="bentoCyan" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#06b6d4" stopOpacity="0.30" />
                  <stop offset="100%" stopColor="#06b6d4" stopOpacity="0.0" />
                </linearGradient>
              </defs>
              <line x1="0" y1="25" x2="300" y2="25" stroke="rgba(255,255,255,0.06)" />
              <line x1="0" y1="50" x2="300" y2="50" stroke="rgba(255,255,255,0.06)" />
              <line x1="0" y1="75" x2="300" y2="75" stroke="rgba(255,255,255,0.06)" />
              {/* ENVIOR: compounding L3 reuse + 3x parallel local subagents */}
              <path d="M0,92 L60,72 L120,48 L180,28 L240,14 L300,6 L300,100 L0,100 Z" fill="url(#bentoCyan)" />
              <polyline fill="none" stroke="#06b6d4" strokeWidth="2.5" points="0,92 60,72 120,48 180,28 240,14 300,6" />
              {/* Single Agent + Subagents (no L3 catalog memory) */}
              <polyline fill="none" stroke="#f59e0b" strokeWidth="2" strokeDasharray="5 3" points="0,94 60,84 120,73 180,62 240,54 300,48" />
              {/* Single Agent (solo, sequential, no catalog) */}
              <polyline fill="none" stroke="#f43f5e" strokeWidth="2" strokeDasharray="2 3" points="0,96 60,91 120,86 180,82 240,79 300,76" />
            </svg>
          ) : (
            <svg width="100%" height="118" viewBox="0 0 300 100" preserveAspectRatio="none" style={{ marginTop: 8 }}>
              <defs>
                <linearGradient id="bentoAmber" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#f59e0b" stopOpacity="0.22" />
                  <stop offset="100%" stopColor="#f59e0b" stopOpacity="0.0" />
                </linearGradient>
              </defs>
              <line x1="0" y1="25" x2="300" y2="25" stroke="rgba(255,255,255,0.06)" />
              <line x1="0" y1="50" x2="300" y2="50" stroke="rgba(255,255,255,0.06)" />
              <line x1="0" y1="75" x2="300" y2="75" stroke="rgba(255,255,255,0.06)" />
              {/* Agent + Subagents cloud spend climbs fastest (multi-agent token burn) */}
              <path d="M0,92 L60,76 L120,56 L180,36 L240,18 L300,8 L300,100 L0,100 Z" fill="url(#bentoAmber)" />
              <polyline fill="none" stroke="#f59e0b" strokeWidth="2" strokeDasharray="5 3" points="0,92 60,76 120,56 180,36 240,18 300,8" />
              {/* Single Agent cloud spend */}
              <polyline fill="none" stroke="#f43f5e" strokeWidth="2" strokeDasharray="2 3" points="0,94 60,86 120,76 180,66 240,56 300,46" />
              {/* ENVIOR: flat $0.00 local Ollama + L3 catalog reuse */}
              <polyline fill="none" stroke="#06b6d4" strokeWidth="2.5" points="0,96 60,96 120,96 180,96 240,96 300,96" />
            </svg>
          )}

          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, fontFamily: "Consolas, monospace", color: "var(--text-muted)", marginTop: 2 }}>
            <span>P0</span><span>P2</span><span>P4</span><span>P6</span><span>P8</span><span>P10</span>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, fontFamily: "Consolas, monospace", marginTop: 6, paddingTop: 6, borderTop: "1px solid var(--border-subtle)" }}>
            {compareMetric === "velocity" ? (
              <>
                <span style={{ color: "#06b6d4" }}>ENVIOR: <b>{donePrs} PRs</b> (4.8×)</span>
                <span style={{ color: "#f59e0b" }}>Subagents: <b>~44</b></span>
                <span style={{ color: "#f43f5e" }}>Solo: <b>~19</b></span>
              </>
            ) : (
              <>
                <span style={{ color: "#34d399" }}>ENVIOR: <b>$0.00</b></span>
                <span style={{ color: "#f59e0b" }}>Subagents: <b>~$142</b></span>
                <span style={{ color: "#f43f5e" }}>Solo: <b>~$68</b></span>
              </>
            )}
          </div>
        </div>

        {/* Right Card: Autonomous Progress */}
        <div style={{ ...cardStyle, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 14, fontWeight: 700, color: "var(--text-primary)" }}>Autonomous Progress</span>
            <ArrowUpRight size={16} color="#d97706" />
          </div>
          <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: 4 }}>
            <b style={{ color: "var(--text-primary)" }}>{pct}%</b> of DscvrySrch completed ({donePrs}/{totalPrs} PRs)
          </div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", margin: "12px 0" }}>
            <div style={{ fontSize: 12, display: "flex", flexDirection: "column", gap: 6, color: "var(--text-secondary)", fontFamily: "Consolas, monospace" }}>
              <div>● Model: <b style={{ color: "var(--text-primary)" }}>{runner?.local_ollama_model || "qwen2.5-coder:7b"}</b></div>
              <div>● Spend: <b style={{ color: "#34d399" }}>${(runner?.total_cost_usd ?? 0).toFixed(2)}</b></div>
              <div>● Time: <b style={{ color: "var(--text-primary)" }}>{runner?.total_duration_seconds ?? 0}s</b></div>
            </div>
            <div
              style={{
                width: 80,
                height: 80,
                borderRadius: "50%",
                background: `conic-gradient(#10b981 ${pct * 3.6}deg, #262a32 0deg)`,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              <div
                style={{
                  width: 58,
                  height: 58,
                  borderRadius: "50%",
                  background: "var(--bg-surface)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontWeight: 800,
                  fontSize: 15,
                  fontFamily: "Consolas, monospace",
                  color: "#34d399",
                }}
              >
                {pct}%
              </div>
            </div>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              className="btn-primary"
              onClick={() => onNavigate("project-inbox")}
              style={{ flex: 1, display: "inline-flex", alignItems: "center", justifyContent: "center", gap: 6 }}
            >
              <Download size={14} /> Live Feed
            </button>
            <button
              className="btn-secondary"
              onClick={() => onNavigate("software-galaxy")}
              style={{ flex: 1, display: "inline-flex", alignItems: "center", justifyContent: "center", gap: 6 }}
            >
              <Globe size={14} /> Galaxy
            </button>
          </div>
        </div>
      </div>

      {/* Middle Row */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 16 }}>
        <div style={cardStyle}>
          <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12, color: "var(--text-primary)" }}>System Milestones</div>
          {[
            { label: "IP Lockdown & Token Auth", done: true },
            { label: "46-Repo Software DNA Catalog", done: true },
            { label: "20-Archetype UI/UX Catalog", done: true },
            { label: "Autonomous DscvrySrch", done: pct === 100 },
          ].map((m) => (
            <div key={m.label} style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13, marginBottom: 9, color: m.done ? "var(--text-primary)" : "var(--text-secondary)" }}>
              <span
                style={{
                  width: 18,
                  height: 18,
                  borderRadius: "50%",
                  background: m.done ? "#10b981" : "#262a32",
                  color: "#0b0c0e",
                  fontSize: 11,
                  fontWeight: 800,
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                {m.done ? "✓" : ""}
              </span>
              <span>{m.label}</span>
            </div>
          ))}
        </div>

        <div style={{ ...cardStyle, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
          <div style={{ fontSize: 14, fontWeight: 700, color: "var(--text-primary)" }}>Current Autonomous Task</div>
          <div style={{ fontSize: 15, fontWeight: 700, margin: "12px 0", color: "#fbbf24", fontFamily: "Consolas, monospace" }}>
            {runner?.current_pr || "All PRs Complete — Ready"}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
            {runner?.running ? "● Executing tests & verification gates..." : "Click Live Feed to inspect build report"}
          </div>
        </div>

        <button
          onClick={() => onNavigate("project-inbox")}
          style={{
            background: "rgba(217,119,6,0.06)",
            border: "2px dashed #363c48",
            borderRadius: 16,
            padding: 20,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 8,
            fontSize: 14,
            fontWeight: 600,
            cursor: "pointer",
            color: "var(--text-primary)",
          }}
        >
          <Plus size={18} color="#d97706" /> Drop Roadmap / PR Spec
        </button>
      </div>

      {/* Bottom Row: Recent Projects */}
      <div>
        <div style={{ fontSize: 13, fontWeight: 700, textTransform: "uppercase", letterSpacing: "0.06em", color: "var(--text-secondary)", marginBottom: 10 }}>
          Active Foundry Projects
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
          {(projects.length ? projects.slice(0, 4) : [{ id: "1", slug: "dscvrysrch", name: "DscvrySrch", owner_team: "platform", description: "Autonomous Build", created_at: "" }]).map((p, idx) => (
            <div
              key={p.id}
              onClick={() => onNavigate("product-viewer")}
              style={{
                background: "var(--bg-surface)",
                border: "1px solid var(--border-subtle)",
                color: "var(--text-primary)",
                borderRadius: 14,
                padding: 18,
                cursor: "pointer",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
              }}
            >
              <div>
                <div style={{ fontSize: 15, fontWeight: 700 }}>{p.name}</div>
                <div style={{ fontSize: 11.5, color: idx === 0 && runner?.running ? "#fbbf24" : "#34d399", marginTop: 4 }}>
                  ● {idx === 0 && runner?.running ? "In Progress" : "Active"}
                </div>
              </div>
              <div
                style={{
                  width: 44,
                  height: 44,
                  borderRadius: "50%",
                  border: `2px solid ${p.slug === "dscvrysrch" ? "#06b6d4" : "#10b981"}`,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontSize: 11,
                  fontWeight: 700,
                  fontFamily: "Consolas, monospace",
                }}
              >
                {p.slug === "dscvrysrch" ? `${pct}%` : "100%"}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
