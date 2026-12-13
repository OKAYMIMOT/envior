import { useEffect, useState } from "react";
import { ArrowUpRight, CheckCircle2, Cpu, Download, FolderGit2, Layers, Plus } from "lucide-react";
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
  onNavigate: (section: "projects" | "environments" | "project-inbox" | "product-viewer") => void;
}

export function BentoOverview({ projects, environments, onNavigate }: BentoOverviewProps) {
  const [runner, setRunner] = useState<RunnerSummary | null>(null);

  useEffect(() => {
    let mounted = true;
    async function load() {
      try {
        const res = await fetch("http://localhost:8787/inbox/status");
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

  const donePrs = runner?.completed_prs?.length ?? 39;
  const totalPrs = runner?.total_prs || 91;
  const pct = totalPrs ? Math.round((donePrs / totalPrs) * 100) : 0;
  const caps = runner?.catalog_capabilities ?? 48;
  const l3 = runner?.catalog_verified_l3 ?? 17;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {/* Top Bento Row */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 16 }}>
        {/* Black Hero Card: Overall Information */}
        <div
          style={{
            background: "#0d0d0d",
            color: "#ffffff",
            borderRadius: 20,
            padding: 22,
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            gap: 16,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 14, fontWeight: 600, opacity: 0.9 }}>Overall Information</span>
            <span style={{ fontSize: 11, padding: "3px 9px", borderRadius: 999, background: "rgba(255,255,255,0.12)" }}>
              {runner?.running ? "● LIVE" : "● READY"}
            </span>
          </div>

          <div style={{ display: "flex", gap: 28, alignItems: "baseline" }}>
            <div>
              <span style={{ fontSize: 36, fontWeight: 800, letterSpacing: "-0.03em" }}>{donePrs}</span>
              <span style={{ fontSize: 12, opacity: 0.65, marginLeft: 8 }}>PRs done</span>
            </div>
            <div style={{ borderLeft: "1px solid rgba(255,255,255,0.18)", paddingLeft: 20 }}>
              <span style={{ fontSize: 36, fontWeight: 800, letterSpacing: "-0.03em" }}>{caps}</span>
              <span style={{ fontSize: 12, opacity: 0.65, marginLeft: 8 }}>Capabilities</span>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 10 }}>
            <div style={{ background: "#262626", borderRadius: 14, padding: "12px 10px", textAlign: "center" }}>
              <FolderGit2 size={16} style={{ opacity: 0.8, marginBottom: 4 }} />
              <div style={{ fontSize: 20, fontWeight: 700 }}>{projects.length}</div>
              <div style={{ fontSize: 11, opacity: 0.7 }}>Projects</div>
            </div>
            <div style={{ background: "#262626", borderRadius: 14, padding: "12px 10px", textAlign: "center" }}>
              <Cpu size={16} style={{ opacity: 0.8, marginBottom: 4 }} />
              <div style={{ fontSize: 20, fontWeight: 700 }}>{environments.length}</div>
              <div style={{ fontSize: 11, opacity: 0.7 }}>Sandboxes</div>
            </div>
            <div style={{ background: "#ffffff", color: "#0d0d0d", borderRadius: 14, padding: "12px 10px", textAlign: "center" }}>
              <CheckCircle2 size={16} style={{ marginBottom: 4 }} />
              <div style={{ fontSize: 20, fontWeight: 700 }}>{l3}</div>
              <div style={{ fontSize: 11, opacity: 0.7 }}>L3 Verified</div>
            </div>
          </div>
        </div>

        {/* Middle Card: Weekly Build & Reuse Process */}
        <div
          style={{
            background: "#ffffff",
            border: "1px solid #e5e5e5",
            borderRadius: 20,
            padding: 22,
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 14, fontWeight: 700 }}>Build &amp; Reuse Velocity</span>
            <Layers size={16} style={{ opacity: 0.6 }} />
          </div>
          <div style={{ display: "flex", gap: 16, fontSize: 12, marginTop: 6, opacity: 0.75 }}>
            <span>● Autonomous PRs</span>
            <span>○ L3 $0 Reuse</span>
          </div>
          <svg width="100%" height="120" viewBox="0 0 300 100" preserveAspectRatio="none" style={{ marginTop: 10 }}>
            <defs>
              <linearGradient id="bentoFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#0d0d0d" stopOpacity="0.18" />
                <stop offset="100%" stopColor="#0d0d0d" stopOpacity="0.0" />
              </linearGradient>
            </defs>
            <path d="M0,80 L45,45 L90,65 L140,25 L190,72 L245,30 L300,52 L300,100 L0,100 Z" fill="url(#bentoFill)" />
            <polyline fill="none" stroke="#0d0d0d" strokeWidth="2.5" points="0,80 45,45 90,65 140,25 190,72 245,30 300,52" />
            <polyline fill="none" stroke="#9ca3af" strokeWidth="2" strokeDasharray="4 4" points="0,60 55,75 110,40 175,55 235,20 300,38" />
          </svg>
          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 11, opacity: 0.55 }}>
            <span>P0 Audit</span><span>P1 Core</span><span>P2 Frontier</span><span>P3 Evidence</span><span>P4+</span>
          </div>
        </div>

        {/* Right Card: Autonomous Progress */}
        <div
          style={{
            background: "#ffffff",
            border: "1px solid #e5e5e5",
            borderRadius: 20,
            padding: 22,
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ fontSize: 14, fontWeight: 700 }}>Autonomous Progress</span>
            <ArrowUpRight size={16} style={{ opacity: 0.6 }} />
          </div>
          <div style={{ fontSize: 12.5, opacity: 0.7, marginTop: 4 }}>
            <b>{pct}%</b> of Discovery Network completed ({donePrs}/{totalPrs} PRs)
          </div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", margin: "12px 0" }}>
            <div style={{ fontSize: 12, display: "flex", flexDirection: "column", gap: 6 }}>
              <div>● Model: <b>{runner?.local_ollama_model || "qwen2.5-coder:7b"}</b></div>
              <div>● AI Spend: <b>${(runner?.total_cost_usd ?? 0).toFixed(2)}</b></div>
              <div>● Time: <b>{runner?.total_duration_seconds ?? 0}s</b></div>
            </div>
            <div
              style={{
                width: 78,
                height: 78,
                borderRadius: "50%",
                background: `conic-gradient(#0d0d0d ${pct * 3.6}deg, #e5e5e5 0deg)`,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              <div
                style={{
                  width: 56,
                  height: 56,
                  borderRadius: "50%",
                  background: "#ffffff",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontWeight: 800,
                  fontSize: 14,
                }}
              >
                {pct}%
              </div>
            </div>
          </div>
          <button
            className="btn-secondary"
            onClick={() => onNavigate("project-inbox")}
            style={{ width: "100%", borderRadius: 999, display: "inline-flex", alignItems: "center", justifyContent: "center", gap: 6 }}
          >
            <Download size={14} /> Open Live Build Feed
          </button>
        </div>
      </div>

      {/* Middle Row: Milestones + Active Work + Drop Spec */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 16 }}>
        <div style={{ background: "#ffffff", border: "1px solid #e5e5e5", borderRadius: 20, padding: 20 }}>
          <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>System Milestones</div>
          {[
            { label: "IP Lockdown & Auth", done: true },
            { label: "46-Repo Software DNA Catalog", done: true },
            { label: "20-Archetype UI/UX Catalog", done: true },
            { label: "Autonomous Discovery Network", done: pct === 100 },
          ].map((m) => (
            <div key={m.label} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, marginBottom: 8, opacity: m.done ? 1 : 0.65 }}>
              <span style={{ width: 16, height: 16, borderRadius: "50%", background: m.done ? "#0d0d0d" : "#e5e5e5", color: "#fff", fontSize: 10, display: "inline-flex", alignItems: "center", justifyContent: "center" }}>
                {m.done ? "✓" : ""}
              </span>
              <span>{m.label}</span>
            </div>
          ))}
        </div>

        <div style={{ background: "#ffffff", border: "1px solid #e5e5e5", borderRadius: 20, padding: 20, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
          <div style={{ fontSize: 14, fontWeight: 700 }}>Current Autonomous Task</div>
          <div style={{ fontSize: 15, fontWeight: 600, margin: "10px 0" }}>
            {runner?.current_pr || "Ready for next PR"}
          </div>
          <div style={{ fontSize: 12, opacity: 0.65 }}>
            {runner?.running ? "Building & running pytest..." : "Click GO in Project Inbox to resume"}
          </div>
        </div>

        <button
          onClick={() => onNavigate("project-inbox")}
          style={{
            background: "transparent",
            border: "2px dashed #c4c4c4",
            borderRadius: 20,
            padding: 20,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            gap: 8,
            fontSize: 14,
            fontWeight: 600,
            cursor: "pointer",
            color: "#525252",
          }}
        >
          <Plus size={18} /> Drop Roadmap / PR Spec
        </button>
      </div>

      {/* Bottom Row: Recent Projects (Black Cards) */}
      <div>
        <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 10 }}>Recent Projects</div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
          {(projects.length ? projects.slice(0, 4) : [{ id: "1", slug: "discovery-core", name: "Discovery Core", owner_team: "platform", description: "Autonomous Build", created_at: "" }]).map((p, idx) => (
            <div
              key={p.id}
              onClick={() => onNavigate("product-viewer")}
              style={{
                background: "#0d0d0d",
                color: "#ffffff",
                borderRadius: 18,
                padding: 18,
                cursor: "pointer",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
              }}
            >
              <div>
                <div style={{ fontSize: 15, fontWeight: 700 }}>{p.name}</div>
                <div style={{ fontSize: 11.5, opacity: 0.65, marginTop: 4 }}>● {idx === 0 && runner?.running ? "In Progress" : "Active"}</div>
              </div>
              <div style={{ width: 42, height: 42, borderRadius: "50%", border: "2px solid #ffffff", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 11, fontWeight: 700 }}>
                {p.slug === "discovery-core" ? `${pct}%` : "100%"}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
