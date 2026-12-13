import { useEffect, useState } from "react";
import { ExternalLink, Play, RefreshCw } from "lucide-react";
import type { Project } from "../api/client";

const PROJECT_URLS: Record<string, string> = {
  "discovery-core": "http://127.0.0.1:8088",
  pulsedesk: "http://127.0.0.1:8088",
  vaultflow: "http://127.0.0.1:8089",
  envior: "https://enviorlab.app",
};

interface ProductViewerProps {
  activeProject?: Project | null;
  projects?: Project[];
}

export function ProductViewerView({ activeProject, projects = [] }: ProductViewerProps) {
  const resolveUrl = (slug?: string) => PROJECT_URLS[(slug || "").toLowerCase()] || "http://127.0.0.1:8088";
  const [baseUrl, setBaseUrl] = useState(() => resolveUrl(activeProject?.slug));
  const [iframeSrc, setIframeSrc] = useState(() => `${resolveUrl(activeProject?.slug)}/`);
  const [probeResult, setProbeResult] = useState<string>("");
  const [probing, setProbing] = useState(false);

  useEffect(() => {
    if (!activeProject?.slug) return;
    const next = resolveUrl(activeProject.slug);
    setBaseUrl(next);
    setIframeSrc(`${next}/?t=${Date.now()}`);
    setProbeResult("");
  }, [activeProject?.id, activeProject?.slug]);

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

  function loadPreview(path = "/docs") {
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

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <input
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="http://127.0.0.1:8088"
            style={{ flex: 1, minWidth: 240, padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border)" }}
          />
          <button className="btn-primary" onClick={() => loadPreview("/")}>
            <RefreshCw size={14} style={{ marginRight: 6 }} /> Load App UI
          </button>
          <button className="btn-secondary" onClick={() => loadPreview("/docs")}>
            API Docs
          </button>
          <button className="btn-secondary" onClick={() => probe("/health")} disabled={probing}>
            <Play size={14} style={{ marginRight: 6 }} /> Test /health
          </button>
          <button className="btn-secondary" onClick={() => probe("/api/v1/capabilities/wired")} disabled={probing}>
            <Play size={14} style={{ marginRight: 6 }} /> Wired Capabilities
          </button>
          <a
            href={`${baseUrl.replace(/\/$/, "")}/`}
            target="_blank"
            rel="noreferrer"
            className="btn-primary"
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              textDecoration: "none",
              color: "#ffffff",
              fontWeight: 600,
            }}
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
