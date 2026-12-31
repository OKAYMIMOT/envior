import { useEffect, useMemo, useState } from "react";
import { ExternalLink, Play, RefreshCw, Trash2 } from "lucide-react";
import { API_BASE, deleteProject, type Project } from "../api/client";

interface PreviewWorkspaceItem {
  slug: string;
  name: string;
  preview_mode: "workspace_asgi" | "workspace_static" | "builtin_snapshot";
  preview_url: string;
  has_runnable_app: boolean;
  has_design_md: boolean;
}

interface ProductViewerProps {
  activeProject?: Project | null;
  projects?: Project[];
  autoReloadKey?: number;
}

export function ProductViewerView({
  activeProject,
  projects = [],
  autoReloadKey = 0,
}: ProductViewerProps) {
  const [workspaces, setWorkspaces] = useState<PreviewWorkspaceItem[]>([]);
  const [deletedSlugs, setDeletedSlugs] = useState<string[]>([]);
  const [selectedSlug, setSelectedSlug] = useState<string>(activeProject?.slug?.toLowerCase() || "");
  const [customPath, setCustomPath] = useState<string>("/");
  const [reloadNonce, setReloadNonce] = useState<number>(0);
  const [probeResult, setProbeResult] = useState<string>("");
  const [probing, setProbing] = useState<boolean>(false);
  const [statusMsg, setStatusMsg] = useState<string>("");

  async function loadWorkspaces() {
    try {
      const res = await fetch(`${API_BASE}/api/v1/preview/workspaces`);
      if (!res.ok) return;
      const data = (await res.json()) as { workspaces?: PreviewWorkspaceItem[] };
      const list = data.workspaces ?? [];
      setWorkspaces(list);
      if (!selectedSlug && list.length > 0) {
        const preferred =
          (activeProject && list.find((w) => w.slug === activeProject.slug.toLowerCase())) ||
          list.find((w) => w.has_runnable_app) ||
          list[0];
        if (preferred) setSelectedSlug(preferred.slug);
      }
    } catch {
      // keep existing state
    }
  }

  useEffect(() => {
    void loadWorkspaces();
  }, [projects.length, autoReloadKey]);

  useEffect(() => {
    if (activeProject?.slug) {
      setSelectedSlug(activeProject.slug.toLowerCase());
      setCustomPath("/");
      setProbeResult("");
    }
  }, [activeProject?.slug]);

  const visibleItems = useMemo(() => {
    const map = new Map<string, PreviewWorkspaceItem>();
    for (const w of workspaces) {
      if (!deletedSlugs.includes(w.slug)) map.set(w.slug, w);
    }
    for (const p of projects) {
      const slug = (p.slug || "").toLowerCase();
      if (!slug || deletedSlugs.includes(slug) || map.has(slug)) continue;
      map.set(slug, {
        slug,
        name: p.name,
        preview_mode: "builtin_snapshot",
        preview_url: `/api/v1/preview/${slug}/`,
        has_runnable_app: false,
        has_design_md: false,
      });
    }
    return Array.from(map.values());
  }, [workspaces, projects, deletedSlugs]);

  const currentItem =
    visibleItems.find((w) => w.slug === selectedSlug) ?? visibleItems[0] ?? null;

  const iframeSrc = currentItem
    ? `${API_BASE}/api/v1/preview/${encodeURIComponent(currentItem.slug)}${
        customPath.startsWith("/") ? customPath : `/${customPath}`
      }?t=${reloadNonce}-${autoReloadKey}`
    : "";

  async function runProbe(path: string) {
    if (!currentItem) return;
    setProbing(true);
    setProbeResult("");
    try {
      const res = await fetch(
        `${API_BASE}/api/v1/preview/${encodeURIComponent(currentItem.slug)}/probe?path=${encodeURIComponent(path)}`
      );
      const data = await res.json();
      setProbeResult(`HTTP ${data.status_code ?? res.status} (${data.source ?? "preview"})\n${JSON.stringify(data.body ?? data, null, 2)}`);
    } catch (err) {
      setProbeResult(`Probe failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setProbing(false);
    }
  }

  async function handleDeleteCurrent() {
    if (!currentItem) return;
    const matchProj = projects.find((p) => p.slug.toLowerCase() === currentItem.slug);
    if (!matchProj) {
      setStatusMsg(`'${currentItem.name}' is a local workspace preview (not a DB project record).`);
      return;
    }
    if (!window.confirm(`Delete project '${matchProj.name}' from ENVIOR?`)) return;
    try {
      await deleteProject(matchProj.id);
      setDeletedSlugs((prev) => [...prev, currentItem.slug]);
      setStatusMsg(`Deleted project '${matchProj.name}'.`);
      await loadWorkspaces();
    } catch (err) {
      setStatusMsg(err instanceof Error ? `Delete failed: ${err.message}` : "Delete failed.");
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ padding: 18 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
          <div>
            <h2 style={{ margin: "0 0 4px 0" }}>Built Product Viewer &amp; Live Tester</h2>
            <p style={{ margin: 0, fontSize: 13, color: "var(--text-secondary)" }}>
              Same-origin live preview &amp; server-side API probe for every ENVIOR workspace and portfolio project — zero CORS or mixed-content errors.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setReloadNonce((n) => n + 1);
              void loadWorkspaces();
            }}
          >
            <RefreshCw size={13} /> Refresh List
          </button>
        </div>

        {/* Project / Workspace Selector Pills */}
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14 }}>
          {visibleItems.map((item) => {
            const isSelected = currentItem?.slug === item.slug;
            return (
              <button
                key={item.slug}
                type="button"
                className={`btn btn-sm ${isSelected ? "btn-primary" : ""}`}
                onClick={() => {
                  setSelectedSlug(item.slug);
                  setCustomPath("/");
                  setProbeResult("");
                  setStatusMsg("");
                  setReloadNonce((n) => n + 1);
                }}
              >
                <span>{item.name}</span>
                <span style={{ opacity: 0.72, fontSize: 11, fontFamily: "monospace" }}>
                  {item.has_runnable_app ? "LIVE APP" : "SNAPSHOT"}
                </span>
              </button>
            );
          })}
        </div>

        {/* Action Bar */}
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <input
            value={currentItem ? `/api/v1/preview/${currentItem.slug}${customPath}` : ""}
            onChange={(e) => {
              const prefix = currentItem ? `/api/v1/preview/${currentItem.slug}` : "";
              const next = e.target.value.startsWith(prefix)
                ? e.target.value.slice(prefix.length) || "/"
                : "/";
              setCustomPath(next);
            }}
            style={{ flex: 1, minWidth: 240, padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border)", fontSize: 13 }}
          />
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setCustomPath("/");
              setReloadNonce((n) => n + 1);
            }}
          >
            <RefreshCw size={13} /> Load App UI
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setCustomPath("/docs");
              setReloadNonce((n) => n + 1);
            }}
          >
            API Docs
          </button>
          <button type="button" className="btn btn-sm" onClick={() => void runProbe("/health")} disabled={probing}>
            <Play size={13} /> Test /health
          </button>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => void runProbe("/api/v1/capabilities/wired")}
            disabled={probing}
          >
            <Play size={13} /> Wired Capabilities
          </button>
          {iframeSrc && (
            <a href={iframeSrc} target="_blank" rel="noreferrer" className="btn btn-sm">
              <ExternalLink size={13} /> Open Window
            </a>
          )}
          <button
            type="button"
            className="btn btn-sm"
            style={{ color: "#f87171", borderColor: "rgba(248,113,113,0.4)" }}
            onClick={() => void handleDeleteCurrent()}
          >
            <Trash2 size={13} /> Delete Project
          </button>
        </div>

        {statusMsg && (
          <div style={{ marginTop: 10, fontSize: 12.5, color: "var(--amber)", fontWeight: 600 }}>
            {statusMsg}
          </div>
        )}

        {probeResult && (
          <pre
            style={{
              marginTop: 12,
              padding: 12,
              borderRadius: 8,
              background: "#0d1117",
              color: "#e6edf3",
              fontSize: 12,
              maxHeight: 200,
              overflow: "auto",
              whiteSpace: "pre-wrap",
            }}
          >
            {probeResult}
          </pre>
        )}
      </div>

      {/* Same-Origin Live Preview Frame */}
      <div className="card" style={{ padding: 0, overflow: "hidden", minHeight: 540 }}>
        {iframeSrc ? (
          <iframe
            key={iframeSrc}
            src={iframeSrc}
            title={currentItem ? `${currentItem.name} Live Preview` : "Live Preview"}
            style={{ width: "100%", height: 560, border: "none", display: "block", background: "#0c1118" }}
          />
        ) : (
          <div style={{ padding: 32, textAlign: "center", color: "var(--text-secondary)", fontSize: 13 }}>
            Select a project or workspace above to inspect its live UI and API health.
          </div>
        )}
      </div>
    </div>
  );
}
