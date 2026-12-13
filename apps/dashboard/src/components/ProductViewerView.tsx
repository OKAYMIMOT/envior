import { useEffect, useMemo, useState } from "react";
import { ExternalLink, Play, RefreshCw } from "lucide-react";
import type { Project } from "../api/client";

const DEFAULT_PROJECT_URLS: Record<string, string> = {
  "discovery-core": "http://localhost:8088",
  vaultflow: "http://localhost:8089",
  pulsedesk: "http://localhost:8090",
  envior: "https://enviorlab.app",
};

const STORAGE_KEY = "envior_product_viewer_urls";

function loadSavedUrls(): Record<string, string> {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as Record<string, string>) : {};
  } catch {
    return {};
  }
}

interface ProductViewerProps {
  activeProject?: Project | null;
  projects?: Project[];
  autoReloadKey?: number;
}

export function ProductViewerView({ activeProject, projects = [], autoReloadKey = 0 }: ProductViewerProps) {
  const sortedProjects = useMemo(
    () =>
      [...projects].sort(
        (a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime()
      ),
    [projects]
  );

  const [savedUrls, setSavedUrls] = useState<Record<string, string>>(() => loadSavedUrls());

  const getUrlForSlug = (slug?: string) => {
    const key = (slug || "").toLowerCase();
    return savedUrls[key] || DEFAULT_PROJECT_URLS[key] || "http://localhost:8088";
  };

  const initialSlug = activeProject?.slug || sortedProjects[0]?.slug || "discovery-core";
  const [selectedSlug, setSelectedSlug] = useState<string>(initialSlug);
  const [baseUrl, setBaseUrl] = useState<string>(() => getUrlForSlug(initialSlug));
  const [iframeSrc, setIframeSrc] = useState<string>(() => `${getUrlForSlug(initialSlug)}/?t=${Date.now()}`);
  const [probeResult, setProbeResult] = useState<string>("");
  const [probing, setProbing] = useState(false);

  // Sync when top-bar activeProject changes or when projects finish loading (default to most recent)
  useEffect(() => {
    const targetSlug = activeProject?.slug || sortedProjects[0]?.slug;
    if (!targetSlug) return;
    setSelectedSlug(targetSlug);
    const next = getUrlForSlug(targetSlug);
    setBaseUrl(next);
    setIframeSrc(`${next.replace(/\/$/, "")}/?t=${Date.now()}`);
    setProbeResult("");
  }, [activeProject?.id, activeProject?.slug, sortedProjects.length]);

  useEffect(() => {
    if (!autoReloadKey) return;
    const clean = baseUrl.replace(/\/$/, "");
    setIframeSrc(`${clean}/?t=${Date.now()}`);
    setProbeResult("");
  }, [autoReloadKey]);

  function selectProjectTab(project: Project) {
    setSelectedSlug(project.slug);
    const next = getUrlForSlug(project.slug);
    setBaseUrl(next);
    setIframeSrc(`${next.replace(/\/$/, "")}/?t=${Date.now()}`);
    setProbeResult("");
  }

  function handleUrlChange(nextUrl: string) {
    setBaseUrl(nextUrl);
    const key = (selectedSlug || "").toLowerCase();
    if (!key) return;
    const updated = { ...savedUrls, [key]: nextUrl };
    setSavedUrls(updated);
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(updated));
    } catch {
      // ignore storage quota errors
    }
  }

  async function probe(path: string) {
    setProbing(true);
    setProbeResult("");
    try {
      const target = `${baseUrl.replace(/\/$/, "")}${path}`;
      const res = await fetch(target);
      const text = await res.text();
      setProbeResult(`GET ${target} -> HTTP ${res.status}\n${text}`);
    } catch (err) {
      setProbeResult(`Error reaching ${baseUrl}${path}: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setProbing(false);
    }
  }

  function loadPreview(path = "/") {
    const clean = baseUrl.replace(/\/$/, "");
    setIframeSrc(`${clean}${path}?t=${Date.now()}`);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ padding: 20 }}>
        <h2 style={{ margin: "0 0 6px 0" }}>Built Product Viewer &amp; Live Tester</h2>
        <p style={{ margin: "0 0 14px 0", opacity: 0.75, fontSize: 13 }}>
          Inspect, test, and interact with any product assembled by Envior Software Foundry.
        </p>

        {sortedProjects.length > 0 && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14 }}>
            {sortedProjects.map((proj) => {
              const isSelected = proj.slug.toLowerCase() === selectedSlug.toLowerCase();
              const projUrl = getUrlForSlug(proj.slug);
              return (
                <button
                  key={proj.id}
                  type="button"
                  className={isSelected ? "btn btn-primary" : "btn"}
                  onClick={() => selectProjectTab(proj)}
                  title={`Load ${proj.name} (${projUrl})`}
                >
                  <span>{proj.name}</span>
                  <span style={{ opacity: 0.75, fontSize: 11, fontFamily: "monospace" }}>
                    {projUrl.replace(/^https?:\/\//, "")}
                  </span>
                </button>
              );
            })}
          </div>
        )}

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <input
            value={baseUrl}
            onChange={(e) => handleUrlChange(e.target.value)}
            placeholder="http://localhost:8088"
            style={{ flex: 1, minWidth: 240, padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border)" }}
          />
          <button className="btn" onClick={() => loadPreview("/")}>
            <RefreshCw size={14} /> Load App UI
          </button>
          <button className="btn" onClick={() => loadPreview("/docs")}>
            API Docs
          </button>
          <button className="btn" onClick={() => probe("/health")} disabled={probing}>
            <Play size={14} /> Test /health
          </button>
          <button className="btn" onClick={() => probe("/api/v1/capabilities/wired")} disabled={probing}>
            <Play size={14} /> Wired Capabilities
          </button>
          <a
            href={`${baseUrl.replace(/\/$/, "")}/`}
            target="_blank"
            rel="noreferrer"
            className="btn"
          >
            <ExternalLink size={14} /> Open Window
          </a>
        </div>

        {probeResult && (
          <pre
            style={{
              marginTop: 12,
              padding: 12,
              borderRadius: 8,
              background: "#161412",
              color: "#f7f5f2",
              fontSize: 12,
              overflowX: "auto",
              whiteSpace: "pre-wrap",
            }}
          >
            {probeResult}
          </pre>
        )}
      </div>

      <div className="card" style={{ padding: 0, overflow: "hidden", height: "68vh" }}>
        <iframe
          title="Built Product Preview"
          src={iframeSrc}
          style={{ width: "100%", height: "100%", border: "none", background: "#ffffff" }}
        />
      </div>
    </div>
  );
}
