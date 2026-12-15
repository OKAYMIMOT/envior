import React, { useEffect, useMemo, useState } from "react";
import { StatePanel, StatusBadge } from "./ui";
import type { CanonicalStatus } from "./ui";

export interface BlueprintNode {
  id: string;
  type: string;
  name: string;
  subsystem: string;
  description: string;
  responsibility: string;
  interfaces: string[];
  dependencies: string[];
  data_ownership: string;
  security_classification: string;
  source_type: string;
  source_reference: string;
  pinned_version_or_commit: string;
  requirements: string[];
  tests: string[];
  maturity: string;
  verification_state: string;
  risks: string[];
  alternatives: string[];
  change_history: Array<{
    revision: number;
    timestamp: string;
    actor: string;
    summary: string;
  }>;
}

export interface BlueprintEdge {
  id: string;
  source_id: string;
  target_id: string;
  relationship_type: string;
  direction: string;
  protocol_or_contract: string;
  data_classification: string;
  failure_behavior: string;
  verification_state: string;
}

export interface BlueprintSubsystem {
  subsystem_id: string;
  label: string;
  node_ids: string[];
  node_count: number;
  collapsed: boolean;
}

export interface BlueprintDocument {
  project_id: string;
  project_name: string;
  revision: number;
  l3_capabilities_reused: string[];
  nodes: BlueprintNode[];
  edges: BlueprintEdge[];
  subsystems: BlueprintSubsystem[];
  collapsed_subsystems: string[];
  revision_notes: string;
}

export interface BlueprintOverlayAnnotation {
  entity_id: string;
  entity_kind: string;
  overlay: string;
  severity: string;
  label: string;
  detail: string;
}

export interface BlueprintDependencyHighlight {
  node_id: string;
  upstream_node_ids: string[];
  downstream_node_ids: string[];
  connecting_edge_ids: string[];
}

export interface BlueprintViewProps {
  projectId?: string;
  apiBase?: string;
}

function mapVerificationToCanonicalStatus(state: string): CanonicalStatus {
  switch (state.toUpperCase()) {
    case "PASS":
      return "verified";
    case "FAIL":
      return "failed";
    case "BLOCKED":
      return "blocked";
    case "STALE":
      return "stale";
    case "NOT_RUN":
      return "not_run";
    case "WAIVED":
      return "unverified";
    default:
      return "unknown";
  }
}

export const BlueprintView: React.FC<BlueprintViewProps> = ({
  projectId = "default-project",
  apiBase = "",
}) => {
  const [doc, setDoc] = useState<BlueprintDocument | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"graph" | "table">("graph");
  const [search, setSearch] = useState<string>("");
  const [overlay, setOverlay] = useState<string>("");
  const [overlayAnnotations, setOverlayAnnotations] = useState<BlueprintOverlayAnnotation[]>([]);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [depHighlight, setDepHighlight] = useState<BlueprintDependencyHighlight | null>(null);
  const [zoom, setZoom] = useState<number>(1);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [exportPreview, setExportPreview] = useState<string | null>(null);

  const loadBlueprint = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set("query", search.trim());
      const qs = params.toString() ? `?${params.toString()}` : "";
      const res = await fetch(`${apiBase}/api/v1/ux/blueprint/${encodeURIComponent(projectId)}${qs}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: BlueprintDocument = await res.json();
      setDoc(data);
      if (!selectedNodeId && data.nodes.length > 0) {
        setSelectedNodeId(data.nodes[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Blueprint");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadBlueprint();
  }, [projectId, search]);

  useEffect(() => {
    if (!overlay) {
      setOverlayAnnotations([]);
      return;
    }
    fetch(`${apiBase}/api/v1/ux/blueprint/${encodeURIComponent(projectId)}/overlays/${overlay}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((data) => setOverlayAnnotations(data.annotations || []))
      .catch(() => setOverlayAnnotations([]));
  }, [projectId, overlay]);

  useEffect(() => {
    if (!selectedNodeId) {
      setDepHighlight(null);
      return;
    }
    fetch(
      `${apiBase}/api/v1/ux/blueprint/${encodeURIComponent(projectId)}/nodes/${encodeURIComponent(selectedNodeId)}/dependencies`
    )
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => setDepHighlight(data))
      .catch(() => setDepHighlight(null));
  }, [projectId, selectedNodeId]);

  const toggleSubsystem = async (subsystemId: string, collapsed: boolean) => {
    const res = await fetch(
      `${apiBase}/api/v1/ux/blueprint/${encodeURIComponent(projectId)}/subsystems/${encodeURIComponent(subsystemId)}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ collapsed }),
      }
    );
    if (res.ok) {
      const updated: BlueprintDocument = await res.json();
      setDoc(updated);
    }
  };

  const handleExport = async (fmt: "mermaid" | "json" | "c4_structurizr") => {
    const res = await fetch(
      `${apiBase}/api/v1/ux/blueprint/${encodeURIComponent(projectId)}/export?format=${fmt}`
    );
    if (res.ok) {
      const data = await res.json();
      setExportPreview(data.content || "");
    }
  };

  const visibleNodes = useMemo(() => {
    if (!doc) return [];
    const collapsed = new Set(doc.collapsed_subsystems || []);
    return doc.nodes.filter((n) => !collapsed.has(n.subsystem));
  }, [doc]);

  const visibleNodeIds = useMemo(() => new Set(visibleNodes.map((n) => n.id)), [visibleNodes]);

  const visibleEdges = useMemo(() => {
    if (!doc) return [];
    return doc.edges.filter((e) => visibleNodeIds.has(e.source_id) && visibleNodeIds.has(e.target_id));
  }, [doc, visibleNodeIds]);

  const annotationMap = useMemo(() => {
    const map = new Map<string, BlueprintOverlayAnnotation>();
    overlayAnnotations.forEach((a) => map.set(a.entity_id, a));
    return map;
  }, [overlayAnnotations]);

  const selectedNode = useMemo(
    () => doc?.nodes.find((n) => n.id === selectedNodeId) || null,
    [doc, selectedNodeId]
  );

  if (loading && !doc) {
    return (
      <StatePanel
        variant="loading"
        title="Loading Project Blueprint"
        message="Retrieving typed architecture nodes, edges, provenance, and overlays."
      />
    );
  }

  if (error || !doc) {
    return (
      <StatePanel
        variant="error"
        title="Blueprint unavailable"
        message={error || "Could not load Blueprint document."}
        actionLabel="Retry"
        onAction={() => void loadBlueprint()}
      />
    );
  }

  const coords: Record<string, { x: number; y: number }> = {};
  visibleNodes.forEach((node, idx) => {
    const col = idx % 4;
    const row = Math.floor(idx / 4);
    coords[node.id] = { x: 32 + col * 230, y: 32 + row * 150 };
  });

  return (
    <div style={{ display: "grid", gap: "16px" }} data-testid="ui09-blueprint-view">
      {/* Header & Controls */}
      <div
        className="card"
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "12px",
        }}
      >
        <div>
          <h2 style={{ fontSize: "16px", fontWeight: 600 }}>
            Architecture Blueprint · {doc.project_name}
          </h2>
          <p className="mono" style={{ fontSize: "12px", color: "var(--text-secondary)", marginTop: "4px" }}>
            rev {doc.revision} · {doc.nodes.length} nodes · {doc.edges.length} edges ·{" "}
            {doc.l3_capabilities_reused.length} L3 capabilities reused
          </p>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", alignItems: "center" }}>
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search nodes, interfaces, reqs…"
            aria-label="Search Blueprint"
            style={{
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              border: "1px solid var(--border-subtle)",
              borderRadius: "8px",
              padding: "6px 10px",
              fontSize: "12.5px",
            }}
          />
          <select
            value={overlay}
            onChange={(e) => setOverlay(e.target.value)}
            aria-label="Blueprint overlay"
            style={{
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              border: "1px solid var(--border-subtle)",
              borderRadius: "8px",
              padding: "6px 10px",
              fontSize: "12.5px",
            }}
          >
            <option value="">Overlay: None</option>
            <option value="security_boundary">Security Boundary</option>
            <option value="requirement_coverage">Requirement Coverage</option>
            <option value="capability_provenance">Capability Provenance</option>
            <option value="risk_verification">Risk & Verification</option>
          </select>
          <button
            type="button"
            className={viewMode === "graph" ? "btn btn-primary" : "btn"}
            onClick={() => setViewMode("graph")}
          >
            Graph
          </button>
          <button
            type="button"
            className={viewMode === "table" ? "btn btn-primary" : "btn"}
            onClick={() => setViewMode("table")}
          >
            Accessible Table
          </button>
          <button type="button" className="btn" onClick={() => void handleExport("mermaid")}>
            Mermaid
          </button>
          <button type="button" className="btn" onClick={() => void handleExport("c4_structurizr")}>
            C4 DSL
          </button>
          <button type="button" className="btn" onClick={() => void handleExport("json")}>
            JSON
          </button>
        </div>
      </div>

      {/* Subsystem Expand/Collapse Strip */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }} role="group" aria-label="Subsystems">
        {doc.subsystems.map((sub) => (
          <button
            key={sub.subsystem_id}
            type="button"
            className="btn"
            onClick={() => void toggleSubsystem(sub.subsystem_id, !sub.collapsed)}
            aria-pressed={!sub.collapsed}
            style={{
              opacity: sub.collapsed ? 0.6 : 1,
              borderColor: sub.collapsed ? "var(--border-subtle)" : "var(--accent)",
            }}
          >
            {sub.collapsed ? "▸" : "▾"} {sub.label} ({sub.node_count})
          </button>
        ))}
      </div>

      {/* Main Split: Graph/Table + Contextual Inspector */}
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 340px", gap: "16px" }}>
        <div className="card" style={{ minHeight: "480px" }}>
          {viewMode === "graph" ? (
            <div>
              <div style={{ display: "flex", gap: "8px", marginBottom: "10px" }}>
                <button type="button" className="btn" onClick={() => setZoom((z) => Math.min(2, z + 0.15))}>
                  Zoom +
                </button>
                <button type="button" className="btn" onClick={() => setZoom((z) => Math.max(0.5, z - 0.15))}>
                  Zoom -
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setZoom(1);
                    setPan({ x: 0, y: 0 });
                  }}
                >
                  Fit
                </button>
                <button type="button" className="btn" onClick={() => setPan((p) => ({ x: p.x - 40, y: p.y }))}>
                  Pan ◀
                </button>
                <button type="button" className="btn" onClick={() => setPan((p) => ({ x: p.x + 40, y: p.y }))}>
                  Pan ▶
                </button>
              </div>
              <div
                style={{
                  position: "relative",
                  background: "var(--bg-canvas)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: "10px",
                  height: "460px",
                  overflow: "hidden",
                }}
              >
                <svg width="100%" height="100%" viewBox="0 0 960 480" role="img" aria-label="Blueprint architecture graph">
                  <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                    {visibleEdges.map((edge) => {
                      const a = coords[edge.source_id];
                      const b = coords[edge.target_id];
                      if (!a || !b) return null;
                      const isHighlighted = depHighlight?.connecting_edge_ids.includes(edge.id);
                      return (
                        <g key={edge.id}>
                          <line
                            x1={a.x + 95}
                            y1={a.y + 38}
                            x2={b.x + 95}
                            y2={b.y + 38}
                            stroke={isHighlighted ? "var(--sky)" : "var(--border-strong)"}
                            strokeWidth={isHighlighted ? 2.4 : 1.4}
                          />
                          <title>
                            {edge.relationship_type} ({edge.direction}) · {edge.protocol_or_contract}
                          </title>
                        </g>
                      );
                    })}
                    {visibleNodes.map((node) => {
                      const pos = coords[node.id];
                      const ann = annotationMap.get(node.id);
                      const isSelected = node.id === selectedNodeId;
                      const isDep =
                        depHighlight?.upstream_node_ids.includes(node.id) ||
                        depHighlight?.downstream_node_ids.includes(node.id);
                      const stroke = isSelected
                        ? "var(--sky)"
                        : ann?.severity === "critical"
                          ? "var(--rose)"
                          : ann?.severity === "warning"
                            ? "var(--amber)"
                            : isDep
                              ? "var(--emerald)"
                              : "var(--border-strong)";
                      return (
                        <g
                          key={node.id}
                          style={{ cursor: "pointer" }}
                          onClick={() => setSelectedNodeId(node.id)}
                        >
                          <rect
                            x={pos.x}
                            y={pos.y}
                            width={190}
                            height={76}
                            rx={10}
                            fill="var(--bg-surface)"
                            stroke={stroke}
                            strokeWidth={isSelected ? 2.2 : 1.5}
                          />
                          <text x={pos.x + 12} y={pos.y + 22} fill="var(--text-primary)" fontSize="11.5" fontWeight={600}>
                            {node.name.slice(0, 23)}
                          </text>
                          <text x={pos.x + 12} y={pos.y + 40} fill="var(--text-secondary)" fontSize="10">
                            {node.type} · {node.subsystem}
                          </text>
                          <text x={pos.x + 12} y={pos.y + 58} fill="var(--sky)" fontSize="10">
                            {ann ? ann.label.slice(0, 26) : `${node.source_type} · ${node.verification_state}`}
                          </text>
                        </g>
                      );
                    })}
                  </g>
                </svg>
                {/* Minimap */}
                <div
                  aria-label="Blueprint minimap"
                  style={{
                    position: "absolute",
                    right: "10px",
                    bottom: "10px",
                    width: "136px",
                    height: "84px",
                    background: "var(--bg-surface)",
                    border: "1px solid var(--border-strong)",
                    borderRadius: "8px",
                    padding: "4px",
                  }}
                >
                  <svg width="100%" height="100%" viewBox="0 0 960 480">
                    {visibleNodes.map((n) => {
                      const pos = coords[n.id];
                      return (
                        <rect
                          key={n.id}
                          x={pos.x}
                          y={pos.y}
                          width={180}
                          height={64}
                          rx={8}
                          fill={n.id === selectedNodeId ? "var(--sky)" : "var(--accent)"}
                          opacity={0.75}
                        />
                      );
                    })}
                  </svg>
                </div>
              </div>
            </div>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "12.5px" }} aria-label="Accessible Blueprint table">
                <thead>
                  <tr>
                    <th style={{ textAlign: "left", padding: "8px" }}>Node</th>
                    <th style={{ textAlign: "left", padding: "8px" }}>Type</th>
                    <th style={{ textAlign: "left", padding: "8px" }}>Subsystem</th>
                    <th style={{ textAlign: "left", padding: "8px" }}>Source</th>
                    <th style={{ textAlign: "left", padding: "8px" }}>Pinned Ref</th>
                    <th style={{ textAlign: "left", padding: "8px" }}>Verification</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleNodes.map((node) => (
                    <tr
                      key={node.id}
                      onClick={() => setSelectedNodeId(node.id)}
                      style={{
                        cursor: "pointer",
                        background: node.id === selectedNodeId ? "var(--bg-elevated)" : "transparent",
                        borderBottom: "1px solid var(--border-subtle)",
                      }}
                    >
                      <td style={{ padding: "8px" }}>
                        <strong>{node.name}</strong>
                        <div className="mono" style={{ fontSize: "11px", color: "var(--text-muted)" }}>
                          {node.id}
                        </div>
                      </td>
                      <td className="mono" style={{ padding: "8px" }}>{node.type}</td>
                      <td style={{ padding: "8px" }}>{node.subsystem}</td>
                      <td className="mono" style={{ padding: "8px" }}>{node.source_type}</td>
                      <td className="mono" style={{ padding: "8px" }}>{node.pinned_version_or_commit}</td>
                      <td style={{ padding: "8px" }}>
                        <StatusBadge status={mapVerificationToCanonicalStatus(node.verification_state)} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Contextual Node Inspector */}
        <aside className="card" aria-label="Blueprint contextual inspector">
          <h3 style={{ fontSize: "14px", fontWeight: 600, marginBottom: "8px" }}>Contextual Inspector</h3>
          {selectedNode ? (
            <div style={{ display: "grid", gap: "8px", fontSize: "12px" }}>
              <div>
                <strong>{selectedNode.name}</strong>
                <div style={{ marginTop: "6px" }}>
                  <StatusBadge status={mapVerificationToCanonicalStatus(selectedNode.verification_state)} />
                </div>
              </div>
              <div className="mono">ID: {selectedNode.id}</div>
              <div>Type: {selectedNode.type}</div>
              <div>Responsibility: {selectedNode.responsibility}</div>
              <div>Data Ownership: {selectedNode.data_ownership}</div>
              <div>Security: {selectedNode.security_classification}</div>
              <div className="mono">
                Source: {selectedNode.source_type} · {selectedNode.source_reference}
              </div>
              <div className="mono">Pinned: {selectedNode.pinned_version_or_commit}</div>
              <div>Maturity: {selectedNode.maturity}</div>
              <div>Requirements: {selectedNode.requirements.join(", ") || "none"}</div>
              <div>Tests: {selectedNode.tests.join(", ") || "none"}</div>
              <div>Risks: {selectedNode.risks.join("; ") || "none"}</div>
              {depHighlight && (
                <div className="mono" style={{ paddingTop: "6px", borderTop: "1px solid var(--border-subtle)" }}>
                  Upstream: {depHighlight.upstream_node_ids.join(", ") || "none"}
                  <br />
                  Downstream: {depHighlight.downstream_node_ids.join(", ") || "none"}
                </div>
              )}
            </div>
          ) : (
            <p style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
              Select any node to inspect its architecture contract, provenance, and evidence.
            </p>
          )}
        </aside>
      </div>

      {exportPreview && (
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "8px" }}>
            <h3 style={{ fontSize: "13.5px", fontWeight: 600 }}>Architecture Export</h3>
            <button type="button" className="btn" onClick={() => setExportPreview(null)}>
              Close
            </button>
          </div>
          <pre
            className="mono"
            style={{
              background: "var(--bg-canvas)",
              border: "1px solid var(--border-subtle)",
              borderRadius: "8px",
              padding: "12px",
              overflowX: "auto",
              maxHeight: "240px",
              fontSize: "11.5px",
            }}
          >
            {exportPreview}
          </pre>
        </div>
      )}
    </div>
  );
};
