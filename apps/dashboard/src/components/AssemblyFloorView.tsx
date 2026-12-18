import { useRef, useState } from "react";
import { Cpu, Download, Play, Plus, Trash2 } from "lucide-react";
import { API_BASE } from "../api/client";

interface ArchNode {
  id: string;
  title: string;
  category: "edge" | "service" | "data" | "ai";
  subtitle: string;
  x: number;
  y: number;
  accent: string;
}

interface ArchEdge {
  from: string;
  to: string;
  label: string;
  color: string;
  dashed?: boolean;
}

const PALETTE: { group: string; items: { title: string; category: ArchNode["category"]; subtitle: string; accent: string }[] }[] = [
  {
    group: "EDGE / GATEWAY",
    items: [
      { title: "AWS ALB / WAF", category: "edge", subtitle: "HTTPS · IP-LOCKED", accent: "#a855f7" },
      { title: "API Gateway", category: "edge", subtitle: "RATE LIMIT · SLOWAPI", accent: "#38bdf8" },
    ],
  },
  {
    group: "SERVICES & AI",
    items: [
      { title: "DscvrySrch", category: "service", subtitle: "FASTAPI · 18 CAPS", accent: "#38bdf8" },
      { title: "AI Agent Swarm", category: "ai", subtitle: "OLLAMA · INSTRUCTOR", accent: "#22c55e" },
      { title: "ENVIOR Foundry", category: "service", subtitle: "REUSE-FIRST PLANNER", accent: "#06b6d4" },
    ],
  },
  {
    group: "DATA & EVENTS",
    items: [
      { title: "PostgreSQL / RDS", category: "data", subtitle: "LEDGER · EVIDENCE", accent: "#f59e0b" },
      { title: "Redis / Arq Cache", category: "data", subtitle: "ASYNC QUEUE · PUBSUB", accent: "#ec4899" },
      { title: "Qdrant Vector DB", category: "data", subtitle: "SEMANTIC MEMORY", accent: "#f97316" },
    ],
  },
];

const INITIAL_NODES: ArchNode[] = [
  { id: "n-alb", title: "AWS ALB / WAF", category: "edge", subtitle: "HTTPS · 47.149.177.84/32", x: 40, y: 60, accent: "#a855f7" },
  { id: "n-core", title: "DscvrySrch", category: "service", subtitle: "FASTAPI · 91 PRS MERGED", x: 320, y: 50, accent: "#38bdf8" },
  { id: "n-ai", title: "AI Agent Swarm", category: "ai", subtitle: "QWEN2.5-CODER · $0.00", x: 610, y: 40, accent: "#22c55e" },
  { id: "n-db", title: "Evidence Ledger DB", category: "data", subtitle: "POSTGRES · IMMUTABLE", x: 320, y: 245, accent: "#f59e0b" },
  { id: "n-cache", title: "Redis / Arq Queue", category: "data", subtitle: "ASYNC JOBS · PUBSUB", x: 610, y: 235, accent: "#ec4899" },
  { id: "n-vec", title: "Qdrant Vector DB", category: "data", subtitle: "SEMANTIC RETRIEVAL", x: 40, y: 245, accent: "#f97316" },
];

const INITIAL_EDGES: ArchEdge[] = [
  { from: "n-alb", to: "n-core", label: "GET / POST", color: "#3b82f6" },
  { from: "n-core", to: "n-ai", label: "RUN AGENT", color: "#22c55e" },
  { from: "n-core", to: "n-db", label: "WRITE", color: "#f59e0b", dashed: true },
  { from: "n-core", to: "n-cache", label: "PUBLISH", color: "#ec4899", dashed: true },
  { from: "n-ai", to: "n-cache", label: "ENQUEUE", color: "#f59e0b", dashed: true },
  { from: "n-core", to: "n-vec", label: "SEARCH", color: "#38bdf8" },
];

export function AssemblyFloorView() {
  const [nodes, setNodes] = useState<ArchNode[]>(INITIAL_NODES);
  const [edges, setEdges] = useState<ArchEdge[]>(INITIAL_EDGES);
  const [selectedId, setSelectedId] = useState<string | null>("n-core");
  const [projectName, setProjectName] = useState("discovery-network");
  const [manifest, setManifest] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);
  const dragNode = useRef<{ id: string; ox: number; oy: number } | null>(null);

  function addNode(item: (typeof PALETTE)[number]["items"][number]) {
    const id = `n-${Date.now()}`;
    const newNode: ArchNode = {
      id,
      title: item.title,
      category: item.category,
      subtitle: item.subtitle,
      x: 160 + (nodes.length % 4) * 140,
      y: 120 + (nodes.length % 3) * 90,
      accent: item.accent,
    };
    setNodes((prev) => [...prev, newNode]);
    if (selectedId) {
      setEdges((prev) => [...prev, { from: selectedId, to: id, label: "CALL", color: item.accent }]);
    }
    setSelectedId(id);
  }

  function removeSelected() {
    if (!selectedId) return;
    setNodes((prev) => prev.filter((n) => n.id !== selectedId));
    setEdges((prev) => prev.filter((e) => e.from !== selectedId && e.to !== selectedId));
    setSelectedId(null);
  }

  async function analyzeArchitecture() {
    setLoading(true);
    try {
      const capsRes = await fetch(`${API_BASE}/api/v1/capabilities?limit=1000`);
      const caps = capsRes.ok ? await capsRes.json() : [];
      const token = localStorage.getItem("envior_api_token") || "";
      const summary = nodes.map((n) => `${n.title} (${n.subtitle})`).join(", ");
      const res = await fetch(`${API_BASE}/api/v1/compositions/plan`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          project_name: projectName,
          requirements: `Assemble system with components: ${summary}`,
          target_stack: { backend: "python", frontend: "typescript" },
          candidates: caps,
        }),
      });
      setManifest(await res.json());
    } finally {
      setLoading(false);
    }
  }

  function exportManifest() {
    const payload = manifest ?? { project_name: projectName, nodes, edges };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${projectName}.architecture.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Top Bar */}
      <div className="card" style={{ padding: "14px 18px", display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Cpu size={18} color="#38bdf8" />
          <div>
            <h2 style={{ margin: 0, fontSize: 17 }}>Assembly Floor — Visual System Architecture</h2>
            <div style={{ fontSize: 12, opacity: 0.7 }}>Click components on the left to add · Drag nodes on the canvas · Analyze live with ENVIOR</div>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <input
            value={projectName}
            onChange={(e) => setProjectName(e.target.value)}
            style={{ width: 170, padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-canvas)", color: "var(--text-primary)", fontSize: 12.5 }}
          />
          <button className="btn-primary" onClick={() => void analyzeArchitecture()} disabled={loading}>
            <Play size={13} style={{ marginRight: 5 }} /> {loading ? "Analyzing..." : "Analyze Architecture"}
          </button>
          <button className="btn-secondary" onClick={exportManifest}>
            <Download size={13} style={{ marginRight: 5 }} /> Export
          </button>
          {selectedId && (
            <button className="btn-secondary" onClick={removeSelected} title="Remove selected node">
              <Trash2 size={13} />
            </button>
          )}
        </div>
      </div>

      {/* Left Component Palette + Interactive Dotted Architecture Canvas */}
      <div style={{ display: "grid", gridTemplateColumns: "230px 1fr", gap: 14, minHeight: 460 }}>
        {/* Left Palette */}
        <div style={{ background: "#0d1017", border: "1px solid #1e2433", borderRadius: 14, padding: 14, color: "#e2e8f0", display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: "0.08em", color: "#94a3b8" }}>COMPONENTS</div>
          {PALETTE.map((grp) => (
            <div key={grp.group} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <div style={{ fontSize: 10, fontWeight: 700, color: "#64748b", letterSpacing: "0.06em" }}>{grp.group}</div>
              {grp.items.map((item) => (
                <button
                  key={item.title}
                  onClick={() => addNode(item)}
                  style={{
                    background: "#141824",
                    border: "1px solid #232a3b",
                    borderLeft: `3px solid ${item.accent}`,
                    borderRadius: 8,
                    padding: "8px 10px",
                    color: "#f1f5f9",
                    textAlign: "left",
                    cursor: "pointer",
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    fontSize: 12,
                  }}
                >
                  <span>{item.title}</span>
                  <Plus size={12} style={{ opacity: 0.6 }} />
                </button>
              ))}
            </div>
          ))}
        </div>

        {/* Interactive Node Canvas */}
        <div
          style={{
            position: "relative",
            background: "#090b12",
            backgroundImage: "radial-gradient(rgba(148,163,184,0.16) 1px, transparent 1px)",
            backgroundSize: "20px 20px",
            border: "1px solid #1e2433",
            borderRadius: 14,
            overflow: "hidden",
            minHeight: 460,
          }}
          onMouseMove={(e) => {
            if (!dragNode.current) return;
            const rect = e.currentTarget.getBoundingClientRect();
            const nx = Math.max(10, Math.min(rect.width - 190, e.clientX - rect.left - dragNode.current.ox));
            const ny = Math.max(10, Math.min(rect.height - 90, e.clientY - rect.top - dragNode.current.oy));
            const targetId = dragNode.current.id;
            setNodes((prev) => prev.map((n) => (n.id === targetId ? { ...n, x: nx, y: ny } : n)));
          }}
          onMouseUp={() => { dragNode.current = null; }}
          onMouseLeave={() => { dragNode.current = null; }}
        >
          {/* SVG Edges + Method Pill Badges */}
          <svg style={{ position: "absolute", inset: 0, width: "100%", height: "100%", pointerEvents: "none" }}>
            {edges.map((ed, idx) => {
              const s = nodes.find((n) => n.id === ed.from);
              const t = nodes.find((n) => n.id === ed.to);
              if (!s || !t) return null;
              const x1 = s.x + 95;
              const y1 = s.y + 40;
              const x2 = t.x + 95;
              const y2 = t.y + 40;
              const mx = (x1 + x2) / 2;
              const my = (y1 + y2) / 2;
              return (
                <g key={idx}>
                  <line
                    x1={x1}
                    y1={y1}
                    x2={x2}
                    y2={y2}
                    stroke={ed.color}
                    strokeWidth="2"
                    strokeDasharray={ed.dashed ? "5 4" : undefined}
                    strokeOpacity="0.85"
                  />
                  <rect x={mx - 34} y={my - 10} width="68" height="20" rx="10" fill={ed.color} />
                  <text x={mx} y={my + 4} textAnchor="middle" fill="#090b12" fontSize="9.5" fontWeight="800">
                    {ed.label}
                  </text>
                </g>
              );
            })}
          </svg>

          {/* Draggable Node Cards */}
          {nodes.map((n) => {
            const isSel = selectedId === n.id;
            return (
              <div
                key={n.id}
                onMouseDown={(e) => {
                  e.stopPropagation();
                  setSelectedId(n.id);
                  const rect = e.currentTarget.getBoundingClientRect();
                  dragNode.current = { id: n.id, ox: e.clientX - rect.left, oy: e.clientY - rect.top };
                }}
                style={{
                  position: "absolute",
                  left: n.x,
                  top: n.y,
                  width: 190,
                  background: "#121622",
                  border: `1.5px solid ${isSel ? "#ffffff" : "#252d40"}`,
                  borderTop: `3px solid ${n.accent}`,
                  borderRadius: 10,
                  padding: "10px 12px",
                  color: "#f8fafc",
                  cursor: "grab",
                  boxShadow: isSel ? `0 0 18px ${n.accent}44` : "0 6px 18px rgba(0,0,0,0.4)",
                  userSelect: "none",
                }}
              >
                <div style={{ fontSize: 13, fontWeight: 700 }}>{n.title}</div>
                <div style={{ fontSize: 10.5, color: "#94a3b8", marginTop: 4, fontFamily: "Consolas, monospace" }}>
                  {n.subtitle}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {manifest && (
        <div className="card" style={{ padding: 16 }}>
          <h3 style={{ margin: "0 0 8px 0" }}>ENVIOR Composition Analysis</h3>
          <pre style={{ margin: 0, padding: 12, borderRadius: 8, background: "#090b12", color: "#e2e8f0", fontSize: 11.5, maxHeight: "34vh", overflowY: "auto" }}>
            {JSON.stringify(manifest, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
