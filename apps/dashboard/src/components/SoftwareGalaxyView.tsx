import { useEffect, useMemo, useRef, useState } from "react";
import { GitBranch, Layers, Maximize2, RefreshCw, Search, ShieldAlert, Zap } from "lucide-react";
import { API_BASE } from "../api/client";

type OverlayMode = "all" | "dependency" | "compatibility";
type VisualStyle = "verified" | "unverified" | "quarantined";

interface SourceEvidence {
  catalog_record_id: string;
  catalog_record_type: string;
  source_repo: string;
  commit_sha: string;
  license: string;
  maturity: string;
  tests_passed: boolean;
  critical_findings: number;
  quarantined: boolean;
  quarantine_reason: string;
  evidence_refs: string[];
  source_files: string[];
  summary: string;
}

interface EdgeProvenance {
  source_record_id: string;
  derivation: string;
  commit_sha: string;
  evidence_refs: string[];
  compatibility_outcome?: string | null;
  reasons: string[];
  confidence: number;
}

interface GalaxyNodeItem {
  node_id: string;
  label: string;
  kind: "repository" | "subsystem" | "component" | "capability" | "dependency";
  repository_id?: string | null;
  maturity?: string | null;
  catalog_record_id?: string | null;
  catalog_record_type?: string | null;
  languages: string[];
  frameworks: string[];
  license: string;
  validated: boolean;
  quarantined: boolean;
  visual_style: VisualStyle;
  source_evidence?: SourceEvidence | null;
  metadata: Record<string, unknown>;
}

interface GalaxyEdgeItem {
  edge_id: string;
  source_id: string;
  target_id: string;
  kind: "contains" | "depends_on" | "implements" | "compatible_with" | "integrates_with";
  weight: number;
  provenance?: EdgeProvenance | null;
}

interface GalaxyFacets {
  languages: string[];
  frameworks: string[];
  maturities: string[];
  licenses: string[];
}

interface GalaxyGraphResponse {
  nodes: GalaxyNodeItem[];
  edges: GalaxyEdgeItem[];
  summary: Record<string, number>;
  facets: GalaxyFacets;
  overlay: OverlayMode;
}

interface NodeInspectionResponse {
  node: GalaxyNodeItem;
  source_evidence: SourceEvidence;
  dna_profile?: Record<string, unknown> | null;
  dependencies: GalaxyNodeItem[];
  dependents: GalaxyNodeItem[];
  compatible_nodes: GalaxyNodeItem[];
  connected_edges: GalaxyEdgeItem[];
}

interface ImpactEntry {
  node_id: string;
  label: string;
  kind: string;
  direction: "upstream" | "downstream";
  depth: number;
  visual_style: VisualStyle;
}

interface ImpactReportResponse {
  target_node_id: string;
  target_label: string;
  upstream_dependencies: ImpactEntry[];
  downstream_dependents: ImpactEntry[];
  affected_edge_ids: string[];
  affected_repositories: string[];
  unverified_risk_nodes: string[];
  quarantined_risk_nodes: string[];
  total_affected_nodes: number;
  impact_score: number;
}

interface NodeComparisonResponse {
  left_node: GalaxyNodeItem;
  right_node: GalaxyNodeItem;
  shared_languages: string[];
  shared_frameworks: string[];
  shared_dependencies: string[];
  stack_overlap_score: number;
  maturity_delta: number;
  license_match: boolean;
  both_validated: boolean;
  compatibility_outcome: string;
  compatibility_reasons: string[];
  recommendations: string[];
}

interface PositionedNode extends GalaxyNodeItem {
  x: number;
  y: number;
  r: number;
}

const KIND_ANCHORS: Record<string, { color: string; cx: number; cy: number; label: string }> = {
  repository: { color: "#10b981", cx: 450, cy: 280, label: "Repositories" },
  subsystem: { color: "#3b82f6", cx: 260, cy: 220, label: "Subsystems" },
  component: { color: "#06b6d4", cx: 640, cy: 230, label: "Components" },
  capability: { color: "#a855f7", cx: 610, cy: 410, label: "Capabilities" },
  dependency: { color: "#f97316", cx: 280, cy: 410, label: "Dependencies" },
};

const EDGE_COLORS: Record<string, string> = {
  contains: "#64748b",
  depends_on: "#3b82f6",
  implements: "#06b6d4",
  compatible_with: "#22c55e",
  integrates_with: "#a855f7",
};

export function SoftwareGalaxyView() {
  const [graph, setGraph] = useState<GalaxyGraphResponse | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [inspection, setInspection] = useState<NodeInspectionResponse | null>(null);
  const [impact, setImpact] = useState<ImpactReportResponse | null>(null);
  const [showImpact, setShowImpact] = useState(false);
  const [compareTargetId, setCompareTargetId] = useState("");
  const [comparison, setComparison] = useState<NodeComparisonResponse | null>(null);

  // Filter & overlay state
  const [query, setQuery] = useState("");
  const [language, setLanguage] = useState("");
  const [framework, setFramework] = useState("");
  const [maturity, setMaturity] = useState("");
  const [licenseFilter, setLicenseFilter] = useState("");
  const [validationFilter, setValidationFilter] = useState<"" | "true" | "false">("");
  const [overlay, setOverlay] = useState<OverlayMode>("all");

  // Pan & zoom state
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{ x: number; y: number } | null>(null);

  async function loadGraph() {
    const params = new URLSearchParams();
    params.set("overlay", overlay);
    params.set("limit", "250");
    if (query.trim()) params.set("query", query.trim());
    if (language) params.set("language", language);
    if (framework) params.set("framework", framework);
    if (maturity) params.set("maturity", maturity);
    if (licenseFilter) params.set("license", licenseFilter);
    if (validationFilter) params.set("validated", validationFilter);

    const res = await fetch(`${API_BASE}/api/v1/galaxy/graph?${params.toString()}`).catch(() => null);
    if (res?.ok) {
      const data: GalaxyGraphResponse = await res.json();
      setGraph(data);
    }
  }

  useEffect(() => {
    void loadGraph();
  }, [overlay, language, framework, maturity, licenseFilter, validationFilter, query]);

  useEffect(() => {
    if (!selectedId) {
      setInspection(null);
      setImpact(null);
      setComparison(null);
      return;
    }
    const encoded = encodeURIComponent(selectedId);
    fetch(`${API_BASE}/api/v1/galaxy/nodes/${encoded}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setInspection(d))
      .catch(() => setInspection(null));

    if (showImpact) {
      fetch(`${API_BASE}/api/v1/galaxy/nodes/${encoded}/impact?max_depth=4`)
        .then((r) => (r.ok ? r.json() : null))
        .then((d) => setImpact(d))
        .catch(() => setImpact(null));
    } else {
      setImpact(null);
    }
  }, [selectedId, showImpact]);

  async function runCompare() {
    if (!selectedId || !compareTargetId || selectedId === compareTargetId) return;
    const params = new URLSearchParams({ left_id: selectedId, right_id: compareTargetId });
    const res = await fetch(`${API_BASE}/api/v1/galaxy/compare?${params.toString()}`).catch(() => null);
    if (res?.ok) {
      setComparison(await res.json());
    }
  }

  const positionedNodes = useMemo<PositionedNode[]>(() => {
    const nodes = graph?.nodes ?? [];
    const counts: Record<string, number> = {};
    return nodes.map((n) => {
      const anchor = KIND_ANCHORS[n.kind] ?? KIND_ANCHORS.capability;
      const idx = counts[n.kind] ?? 0;
      counts[n.kind] = idx + 1;
      const angle = idx * 1.25 + 0.35;
      const dist = 36 + (idx % 6) * 26 + Math.floor(idx / 6) * 20;
      return {
        ...n,
        x: anchor.cx + Math.cos(angle) * dist,
        y: anchor.cy + Math.sin(angle) * dist,
        r: n.kind === "repository" ? 12 : n.validated ? 8 : 7,
      };
    });
  }, [graph?.nodes]);

  const nodeMap = useMemo(() => {
    const map = new Map<string, PositionedNode>();
    for (const n of positionedNodes) map.set(n.node_id, n);
    return map;
  }, [positionedNodes]);

  const impactUpstreamIds = useMemo(
    () => new Set((impact?.upstream_dependencies ?? []).map((e) => e.node_id)),
    [impact]
  );
  const impactDownstreamIds = useMemo(
    () => new Set((impact?.downstream_dependents ?? []).map((e) => e.node_id)),
    [impact]
  );

  const focusNeighborIds = useMemo(() => {
    const focus = hoveredId || selectedId;
    if (!focus) return null;
    const set = new Set<string>([focus]);
    for (const e of graph?.edges ?? []) {
      if (e.source_id === focus) set.add(e.target_id);
      if (e.target_id === focus) set.add(e.source_id);
    }
    if (showImpact && impact) {
      impactUpstreamIds.forEach((id) => set.add(id));
      impactDownstreamIds.forEach((id) => set.add(id));
    }
    return set;
  }, [hoveredId, selectedId, graph?.edges, showImpact, impact, impactUpstreamIds, impactDownstreamIds]);

  const facets = graph?.facets ?? { languages: [], frameworks: [], maturities: [], licenses: [] };
  const summary = graph?.summary ?? {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* Top Toolbar & Filters */}
      <div className="card" style={{ padding: "14px 18px", display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Software Galaxy &amp; DNA Explorer</h2>
            <div style={{ fontSize: 12, opacity: 0.72, marginTop: 2 }}>
              Every node maps to a real catalog record · Solid = Verified · Dashed Amber = Unverified · Dashed Rose = Quarantined
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, border: "1px solid var(--border-subtle)", borderRadius: 8, padding: "5px 10px" }}>
              <Search size={13} />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search catalog nodes..."
                style={{ background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 12.5, width: 165 }}
              />
            </div>
            <button className="btn-secondary" onClick={() => setZoom((z) => Math.max(0.5, +(z - 0.15).toFixed(2)))}>-</button>
            <button className="btn-secondary" onClick={() => setZoom((z) => Math.min(2.2, +(z + 0.15).toFixed(2)))}>+</button>
            <button className="btn-secondary" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }} title="Reset view"><Maximize2 size={13} /></button>
            <button className="btn-secondary" onClick={() => void loadGraph()} title="Refresh"><RefreshCw size={13} /></button>
          </div>
        </div>

        {/* Filter & Overlay Bar */}
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", fontSize: 12 }}>
          <select value={language} onChange={(e) => setLanguage(e.target.value)} aria-label="Filter by language">
            <option value="">All Languages</option>
            {facets.languages.map((l) => <option key={l} value={l}>{l}</option>)}
          </select>
          <select value={framework} onChange={(e) => setFramework(e.target.value)} aria-label="Filter by framework">
            <option value="">All Frameworks</option>
            {facets.frameworks.map((f) => <option key={f} value={f}>{f}</option>)}
          </select>
          <select value={maturity} onChange={(e) => setMaturity(e.target.value)} aria-label="Filter by maturity">
            <option value="">All Maturities</option>
            {(facets.maturities.length ? facets.maturities : ["L0", "L1", "L2", "L3", "L4", "L5"]).map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>
          <select value={licenseFilter} onChange={(e) => setLicenseFilter(e.target.value)} aria-label="Filter by license">
            <option value="">All Licenses</option>
            {facets.licenses.map((lic) => <option key={lic} value={lic}>{lic}</option>)}
          </select>
          <select value={validationFilter} onChange={(e) => setValidationFilter(e.target.value as "" | "true" | "false")} aria-label="Filter by validation">
            <option value="">All Validation States</option>
            <option value="true">Verified Only</option>
            <option value="false">Unverified Only</option>
          </select>

          <div style={{ display: "flex", gap: 4, marginLeft: "auto", alignItems: "center" }}>
            <Layers size={13} />
            {(["all", "dependency", "compatibility"] as OverlayMode[]).map((mode) => (
              <button
                key={mode}
                className={overlay === mode ? "btn-primary" : "btn-secondary"}
                onClick={() => setOverlay(mode)}
                style={{ fontSize: 11.5, padding: "4px 9px", textTransform: "capitalize" }}
              >
                {mode}
              </button>
            ))}
            <button
              className={showImpact ? "btn-primary" : "btn-secondary"}
              onClick={() => setShowImpact((v) => !v)}
              style={{ fontSize: 11.5, padding: "4px 9px", display: "inline-flex", alignItems: "center", gap: 4 }}
            >
              <Zap size={12} /> Impact
            </button>
          </div>
        </div>
      </div>

      {/* Main Constellation + Inspector/Comparison Sidebar */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 340px", gap: 14, minHeight: "68vh" }}>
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
              {(graph?.edges ?? []).map((e) => {
                const s = nodeMap.get(e.source_id);
                const t = nodeMap.get(e.target_id);
                if (!s || !t) return null;
                const active = !focusNeighborIds || (focusNeighborIds.has(s.node_id) && focusNeighborIds.has(t.node_id));
                const isImpactEdge = showImpact && impact?.affected_edge_ids.includes(e.edge_id);
                const strokeColor = isImpactEdge ? "#f97316" : EDGE_COLORS[e.kind] || "#64748b";
                return (
                  <line
                    key={e.edge_id}
                    x1={s.x}
                    y1={s.y}
                    x2={t.x}
                    y2={t.y}
                    stroke={strokeColor}
                    strokeDasharray={e.kind === "compatible_with" ? "4 3" : undefined}
                    strokeOpacity={isImpactEdge ? 0.9 : active ? 0.42 : 0.06}
                    strokeWidth={isImpactEdge ? 2.2 : active ? 1.2 : 0.6}
                  />
                );
              })}

              {positionedNodes.map((n) => {
                const active = !focusNeighborIds || focusNeighborIds.has(n.node_id);
                const isSel = selectedId === n.node_id;
                const isUpstream = showImpact && impactUpstreamIds.has(n.node_id);
                const isDownstream = showImpact && impactDownstreamIds.has(n.node_id);
                const baseColor = KIND_ANCHORS[n.kind]?.color ?? "#93c5fd";
                const isUnverified = n.visual_style === "unverified";
                const isQuarantined = n.visual_style === "quarantined";
                const strokeColor = isSel
                  ? "#ffffff"
                  : isDownstream
                    ? "#f97316"
                    : isUpstream
                      ? "#3b82f6"
                      : isQuarantined
                        ? "#f43f5e"
                        : isUnverified
                          ? "#d97706"
                          : "#10b981";
                return (
                  <g
                    key={n.node_id}
                    style={{ cursor: "pointer", transition: "opacity 0.15s ease" }}
                    opacity={active ? 1 : 0.14}
                    onMouseEnter={() => setHoveredId(n.node_id)}
                    onMouseLeave={() => setHoveredId(null)}
                    onClick={(ev) => {
                      ev.stopPropagation();
                      setSelectedId(n.node_id);
                    }}
                  >
                    <circle
                      cx={n.x}
                      cy={n.y}
                      r={isSel ? n.r + 3 : n.r}
                      fill={isUnverified || isQuarantined ? "#0b0c0e" : baseColor}
                      stroke={strokeColor}
                      strokeWidth={isSel ? 2.8 : isUnverified || isQuarantined ? 2 : 1.4}
                      strokeDasharray={isUnverified || isQuarantined ? "3 2" : undefined}
                    />
                    {(n.r >= 10 || (active && focusNeighborIds)) && (
                      <text
                        x={n.x + n.r + 5}
                        y={n.y + 3}
                        fill="#e2e8f0"
                        fontSize={n.kind === "repository" ? 11 : 9.5}
                        fontWeight={n.kind === "repository" ? 700 : 500}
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

        {/* Right Inspector, Impact & Compare Sidebar */}
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="card" style={{ padding: 12, fontSize: 12 }}>
            <div style={{ fontWeight: 700, textTransform: "uppercase", opacity: 0.7, marginBottom: 6 }}>
              Catalog Summary
            </div>
            <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
              <span>Nodes: <b>{summary.total_nodes ?? 0}</b></span>
              <span>Edges: <b>{summary.total_edges ?? 0}</b></span>
              <span style={{ color: "#10b981" }}>Verified: <b>{summary.verified_count ?? 0}</b></span>
              <span style={{ color: "#d97706" }}>Unverified: <b>{summary.unverified_count ?? 0}</b></span>
            </div>
          </div>

          <div className="card" style={{ padding: 14, flex: 1, overflowY: "auto", maxHeight: "54vh" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 8 }}>
              <GitBranch size={14} />
              <strong style={{ fontSize: 13 }}>
                {inspection ? inspection.node.label : "Node & Evidence Inspector"}
              </strong>
            </div>

            {inspection ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 8, fontSize: 12 }}>
                <div>
                  <b>Record:</b> <code>{inspection.source_evidence.catalog_record_id}</code> ({inspection.source_evidence.catalog_record_type})
                </div>
                <div>
                  <b>Maturity:</b> {inspection.source_evidence.maturity} · <b>License:</b> {inspection.source_evidence.license} ·{" "}
                  <b>State:</b>{" "}
                  <span style={{ color: inspection.node.validated ? "#10b981" : "#d97706", fontWeight: 600 }}>
                    {inspection.node.visual_style}
                  </span>
                </div>
                {inspection.source_evidence.commit_sha && (
                  <div><b>Commit:</b> <code>{inspection.source_evidence.commit_sha.slice(0, 12)}</code></div>
                )}
                {inspection.source_evidence.summary && (
                  <div style={{ opacity: 0.85 }}>{inspection.source_evidence.summary}</div>
                )}
                {inspection.source_evidence.evidence_refs.length > 0 && (
                  <div>
                    <b>Source Evidence:</b>
                    <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>
                      {inspection.source_evidence.evidence_refs.slice(0, 5).map((ref) => (
                        <li key={ref}><code>{ref}</code></li>
                      ))}
                    </ul>
                  </div>
                )}

                {inspection.connected_edges.length > 0 && (
                  <div>
                    <b>Relationships &amp; Provenance ({inspection.connected_edges.length}):</b>
                    <ul style={{ margin: "4px 0 0 16px", padding: 0 }}>
                      {inspection.connected_edges.slice(0, 6).map((e) => (
                        <li key={e.edge_id}>
                          <code>{e.kind}</code> → {e.provenance?.derivation || "graph"}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {showImpact && impact && (
                  <div style={{ padding: 8, borderRadius: 8, background: "rgba(249, 115, 22, 0.10)", border: "1px solid rgba(249, 115, 22, 0.35)" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 5, fontWeight: 700 }}>
                      <ShieldAlert size={13} /> Impact Score: {impact.impact_score}/100
                    </div>
                    <div>
                      Upstream: <b>{impact.upstream_dependencies.length}</b> · Downstream: <b>{impact.downstream_dependents.length}</b>
                    </div>
                    {impact.unverified_risk_nodes.length > 0 && (
                      <div style={{ color: "#d97706", marginTop: 3 }}>
                        Unverified risk nodes: {impact.unverified_risk_nodes.length}
                      </div>
                    )}
                  </div>
                )}

                {/* Compare with another node */}
                <div style={{ borderTop: "1px solid var(--border-subtle)", paddingTop: 8 }}>
                  <div style={{ fontWeight: 600, marginBottom: 4 }}>Compare With Node</div>
                  <div style={{ display: "flex", gap: 6 }}>
                    <select
                      value={compareTargetId}
                      onChange={(e) => setCompareTargetId(e.target.value)}
                      style={{ flex: 1, fontSize: 11.5 }}
                      aria-label="Compare target node"
                    >
                      <option value="">Select target...</option>
                      {positionedNodes
                        .filter((n) => n.node_id !== selectedId)
                        .map((n) => (
                          <option key={n.node_id} value={n.node_id}>{n.label}</option>
                        ))}
                    </select>
                    <button className="btn-secondary" onClick={() => void runCompare()} style={{ fontSize: 11.5 }}>
                      Compare
                    </button>
                  </div>
                  {comparison && (
                    <div style={{ marginTop: 6, padding: 8, borderRadius: 8, background: "#050608", color: "#cbd5e1", fontSize: 11 }}>
                      <div>Stack overlap: <b>{Math.round(comparison.stack_overlap_score * 100)}%</b> · Maturity Δ: <b>{comparison.maturity_delta}</b></div>
                      <div>Compatibility: <b>{comparison.compatibility_outcome}</b></div>
                      {comparison.recommendations.map((rec, i) => (
                        <div key={i} style={{ marginTop: 3, opacity: 0.9 }}>• {rec}</div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div style={{ fontSize: 12, opacity: 0.65 }}>
                Click any node in the constellation to inspect its catalog record, source evidence, Software DNA, provenance edges, impact radius, or compare it with another node.
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
