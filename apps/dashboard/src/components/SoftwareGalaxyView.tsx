import { useEffect, useMemo, useRef, useState } from "react";
import { GitBranch, Maximize2, RefreshCw, Search } from "lucide-react";

interface RepoItem {
  id: string;
  name: string;
  source_url: string;
  commit_sha: string;
  license: string;
  status: string;
}

interface CapItem {
  id: string;
  name: string;
  level: string;
  summary: string;
  maturity: string;
  source?: { repository?: string; license?: string; commit?: string };
}

type ClusterKey = "core" | "ai" | "ui" | "data" | "infra" | "capability";

const CLUSTERS: Record<ClusterKey, { label: string; color: string; cx: number; cy: number }> = {
  core: { label: "Core & Platform", color: "#ef4444", cx: 450, cy: 250 },
  ai: { label: "AI & Agents", color: "#f97316", cx: 640, cy: 210 },
  ui: { label: "UI & Design", color: "#a855f7", cx: 250, cy: 240 },
  data: { label: "Data & APIs", color: "#3b82f6", cx: 470, cy: 430 },
  infra: { label: "Infra & Ops", color: "#22c55e", cx: 290, cy: 390 },
  capability: { label: "Capabilities", color: "#93c5fd", cx: 610, cy: 400 },
};

function classifyRepo(name: string): ClusterKey {
  const n = name.toLowerCase();
  if (n.startsWith("ui-") || n.includes("zustand") || n.includes("harborlight")) return "ui";
  if (n.includes("ai") || n.includes("swarm") || n.includes("instructor") || n.includes("qdrant")) return "ai";
  if (n.includes("stripe") || n.includes("resend") || n.includes("pypdf") || n.includes("trafilatura")) return "data";
  if (n.includes("arq") || n.includes("structlog") || n.includes("slowapi") || n.includes("unleash") || n.includes("casbin") || n.includes("movingon")) return "infra";
  return "core";
}

interface GraphNode {
  id: string;
  label: string;
  cluster: ClusterKey;
  x: number;
  y: number;
  r: number;
  kind: "repo" | "capability";
  repo?: RepoItem;
  cap?: CapItem;
}

interface GraphEdge {
  source: string;
  target: string;
  color: string;
}

export function SoftwareGalaxyView() {
  const [repos, setRepos] = useState<RepoItem[]>([]);
  const [caps, setCaps] = useState<CapItem[]>([]);
  const [selected, setSelected] = useState<GraphNode | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [dna, setDna] = useState<Record<string, unknown> | null>(null);
  const [query, setQuery] = useState("");
  const [enabledClusters, setEnabledClusters] = useState<Record<ClusterKey, boolean>>({
    core: true,
    ai: true,
    ui: true,
    data: true,
    infra: true,
    capability: true,
  });
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{ x: number; y: number } | null>(null);

  async function load() {
    const [rRes, cRes] = await Promise.all([
      fetch("/api/v1/repositories?limit=100").catch(() => null),
      fetch("/api/v1/capabilities").catch(() => null),
    ]);
    if (rRes?.ok) setRepos(await rRes.json());
    if (cRes?.ok) setCaps(await cRes.json());
  }

  useEffect(() => {
    void load();
  }, []);

  useEffect(() => {
    if (!selected?.repo) {
      setDna(null);
      return;
    }
    fetch(`/api/v1/software-dna/${selected.repo.id}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setDna(d?.dna || null))
      .catch(() => setDna(null));
  }, [selected?.id]);

  const { nodes, edges } = useMemo(() => {
    const uniqueRepos: RepoItem[] = [];
    const seen = new Set<string>();
    for (const r of repos) {
      if (!seen.has(r.name)) {
        seen.add(r.name);
        uniqueRepos.push(r);
      }
    }

    const builtNodes: GraphNode[] = [];
    const builtEdges: GraphEdge[] = [];
    const clusterCounts: Record<ClusterKey, number> = { core: 0, ai: 0, ui: 0, data: 0, infra: 0, capability: 0 };

    // Central ENVIOR Hub
    builtNodes.push({
      id: "hub-envior",
      label: "ENVIOR Foundry",
      cluster: "core",
      x: 450,
      y: 300,
      r: 22,
      kind: "repo",
    });

    const repoNodeByName = new Map<string, GraphNode>();

    uniqueRepos.forEach((r) => {
      const ck = classifyRepo(r.name);
      const idx = clusterCounts[ck]++;
      const base = CLUSTERS[ck];
      const angle = idx * 1.15 + 0.4;
      const dist = 48 + (idx % 5) * 28 + Math.floor(idx / 5) * 22;
      const node: GraphNode = {
        id: `repo-${r.id}`,
        label: r.name,
        cluster: ck,
        x: base.cx + Math.cos(angle) * dist,
        y: base.cy + Math.sin(angle) * dist,
        r: r.status === "ANALYZED" ? 11 : 7,
        kind: "repo",
        repo: r,
      };
      builtNodes.push(node);
      repoNodeByName.set(r.name.toLowerCase(), node);
      builtEdges.push({ source: "hub-envior", target: node.id, color: CLUSTERS[ck].color });
    });

    caps.slice(0, 40).forEach((c, idx) => {
      const parentKey = Array.from(repoNodeByName.keys()).find((k) => c.name.toLowerCase().startsWith(k));
      const parent = parentKey ? repoNodeByName.get(parentKey) : undefined;
      const angle = idx * 1.37;
      const px = parent ? parent.x + Math.cos(angle) * 42 : CLUSTERS.capability.cx + Math.cos(angle) * (40 + (idx % 6) * 18);
      const py = parent ? parent.y + Math.sin(angle) * 42 : CLUSTERS.capability.cy + Math.sin(angle) * (40 + (idx % 6) * 18);
      const cNode: GraphNode = {
        id: `cap-${c.id}`,
        label: c.name,
        cluster: "capability",
        x: px,
        y: py,
        r: c.maturity === "L3" ? 7 : 5,
        kind: "capability",
        cap: c,
      };
      builtNodes.push(cNode);
      if (parent) {
        builtEdges.push({ source: parent.id, target: cNode.id, color: "#93c5fd" });
      }
    });

    return { nodes: builtNodes, edges: builtEdges };
  }, [repos, caps]);

  const visibleNodes = nodes.filter((n) => {
    if (!enabledClusters[n.cluster]) return false;
    if (query && !n.label.toLowerCase().includes(query.toLowerCase()) && n.id !== "hub-envior") return false;
    return true;
  });
  const visibleIds = new Set(visibleNodes.map((n) => n.id));
  const visibleEdges = edges.filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target));

  const neighborIds = useMemo(() => {
    const focus = hoveredId || selected?.id;
    if (!focus) return null;
    const set = new Set<string>([focus]);
    for (const e of visibleEdges) {
      if (e.source === focus) set.add(e.target);
      if (e.target === focus) set.add(e.source);
    }
    return set;
  }, [hoveredId, selected?.id, visibleEdges]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Top Toolbar */}
      <div className="card" style={{ padding: "14px 18px", display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Software Galaxy — Interactive Ecosystem Constellation</h2>
          <div style={{ fontSize: 12, opacity: 0.7, marginTop: 2 }}>
            Drag to pan · Hover to isolate neighborhood · Click any node to inspect Software DNA or Capability Contract
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, border: "1px solid var(--border-subtle)", borderRadius: 8, padding: "5px 10px" }}>
            <Search size={13} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search nodes..."
              style={{ background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 12.5, width: 150 }}
            />
          </div>
          <button className="btn-secondary" onClick={() => setZoom((z) => Math.max(0.5, +(z - 0.15).toFixed(2)))}>-</button>
          <button className="btn-secondary" onClick={() => setZoom((z) => Math.min(2.2, +(z + 0.15).toFixed(2)))}>+</button>
          <button className="btn-secondary" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }} title="Reset view"><Maximize2 size={13} /></button>
          <button className="btn-secondary" onClick={() => void load()} title="Refresh"><RefreshCw size={13} /></button>
        </div>
      </div>

      {/* Main Constellation + Right Control/Inspector Sidebar */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 310px", gap: 14, minHeight: "68vh" }}>
        <div
          style={{
            background: "#050608",
            borderRadius: 14,
            border: "1px solid #1e222b",
            overflow: "hidden",
            position: "relative",
            cursor: dragRef.current ? "grabbing" : "grab",
          }}
          onMouseDown={(e) => {
            dragRef.current = { x: e.clientX - pan.x, y: e.clientY - pan.y };
          }}
          onMouseMove={(e) => {
            if (!dragRef.current) return;
            setPan({ x: e.clientX - dragRef.current.x, y: e.clientY - dragRef.current.y });
          }}
          onMouseUp={() => { dragRef.current = null; }}
          onMouseLeave={() => { dragRef.current = null; }}
          onWheel={(e) => {
            e.preventDefault();
            setZoom((z) => Math.min(2.2, Math.max(0.5, +(z + (e.deltaY < 0 ? 0.1 : -0.1)).toFixed(2))));
          }}
        >
          <svg width="100%" height="100%" viewBox="0 0 900 600" style={{ display: "block" }}>
            <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
              {visibleEdges.map((e, i) => {
                const s = visibleNodes.find((n) => n.id === e.source);
                const t = visibleNodes.find((n) => n.id === e.target);
                if (!s || !t) return null;
                const active = !neighborIds || (neighborIds.has(s.id) && neighborIds.has(t.id));
                return (
                  <line
                    key={i}
                    x1={s.x}
                    y1={s.y}
                    x2={t.x}
                    y2={t.y}
                    stroke={e.color}
                    strokeOpacity={active ? 0.35 : 0.05}
                    strokeWidth={active ? 1.2 : 0.6}
                  />
                );
              })}

              {visibleNodes.map((n) => {
                const active = !neighborIds || neighborIds.has(n.id);
                const isSel = selected?.id === n.id;
                const color = CLUSTERS[n.cluster].color;
                return (
                  <g
                    key={n.id}
                    style={{ cursor: "pointer", transition: "opacity 0.15s ease" }}
                    opacity={active ? 1 : 0.14}
                    onMouseEnter={() => setHoveredId(n.id)}
                    onMouseLeave={() => setHoveredId(null)}
                    onClick={(ev) => {
                      ev.stopPropagation();
                      setSelected(n);
                    }}
                  >
                    <circle
                      cx={n.x}
                      cy={n.y}
                      r={isSel ? n.r + 3 : n.r}
                      fill={color}
                      stroke={isSel ? "#ffffff" : "rgba(255,255,255,0.22)"}
                      strokeWidth={isSel ? 2.5 : 1}
                    />
                    {(n.r >= 10 || active && neighborIds) && (
                      <text
                        x={n.x + n.r + 5}
                        y={n.y + 3}
                        fill="#e2e8f0"
                        fontSize={n.id === "hub-envior" ? 12 : 9.5}
                        fontWeight={n.id === "hub-envior" ? 700 : 500}
                        style={{ pointerEvents: "none", userSelect: "none" }}
                      >
                        {n.label}
                      </text>
                    )}
                  </g>
                );
              })}
            </g>
          </svg>
        </div>

        {/* Right Cluster Controls & Live Inspector */}
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="card" style={{ padding: 14 }}>
            <div style={{ fontSize: 12, fontWeight: 700, textTransform: "uppercase", opacity: 0.7, marginBottom: 8 }}>
              Clusters ({visibleNodes.length} nodes)
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {(Object.keys(CLUSTERS) as ClusterKey[]).map((ck) => (
                <label key={ck} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5, cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={enabledClusters[ck]}
                    onChange={() => setEnabledClusters((prev) => ({ ...prev, [ck]: !prev[ck] }))}
                  />
                  <span style={{ width: 10, height: 10, borderRadius: "50%", background: CLUSTERS[ck].color }} />
                  <span>{CLUSTERS[ck].label}</span>
                </label>
              ))}
            </div>
          </div>

          <div className="card" style={{ padding: 14, flex: 1, overflowY: "auto", maxHeight: "42vh" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 8 }}>
              <GitBranch size={14} />
              <strong style={{ fontSize: 13 }}>{selected ? selected.label : "Node Inspector"}</strong>
            </div>
            {selected?.repo && (
              <>
                <div style={{ fontSize: 11.5, opacity: 0.75, marginBottom: 8 }}>
                  Status: <b>{selected.repo.status}</b> · License: <b>{selected.repo.license}</b> · SHA: <code>{selected.repo.commit_sha.slice(0, 7)}</code>
                </div>
                <pre style={{ margin: 0, padding: 10, borderRadius: 8, background: "#050608", color: "#cbd5e1", fontSize: 11, whiteSpace: "pre-wrap" }}>
                  {dna ? JSON.stringify(dna, null, 2).slice(0, 1800) : "Loading or no Software DNA yet."}
                </pre>
              </>
            )}
            {selected?.cap && (
              <div style={{ fontSize: 12, display: "flex", flexDirection: "column", gap: 6 }}>
                <div><b>Maturity:</b> {selected.cap.maturity} · <b>Level:</b> {selected.cap.level}</div>
                <div><b>License:</b> {selected.cap.source?.license || "unknown"}</div>
                <div style={{ opacity: 0.85 }}>{selected.cap.summary}</div>
              </div>
            )}
            {!selected && (
              <div style={{ fontSize: 12, opacity: 0.65 }}>
                Click any glowing node in the constellation to inspect its Software DNA, provenance, or capability contract.
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
