import { useEffect, useMemo, useState } from "react";
import { ExternalLink, Play, RefreshCw, Trash2 } from "lucide-react";
import type { Project } from "../api/client";

const DEFAULT_PROJECT_URLS: Record<string, string> = {
  "dscvrysrch": "http://localhost:5174",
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

const BRIDGE_URL = "http://127.0.0.1:8787";

function extractLocalPort(url: string): number | null {
  try {
    const parsed = new URL(url);
    if (parsed.hostname !== "localhost" && parsed.hostname !== "127.0.0.1") return null;
    if (parsed.port) return Number(parsed.port);
    return parsed.protocol === "https:" ? 443 : 80;
  } catch {
    return null;
  }
}

async function ensureLocalPreviewRunning(slug: string | undefined, targetBase: string): Promise<void> {
  if (!slug) return;
  const port = extractLocalPort(targetBase);
  if (!port) return;
  try {
    await fetch(`${BRIDGE_URL}/preview/ensure`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ slug, port }),
    });
  } catch {
    // Bridge offline or non-workspace app — fall through to direct fetch
  }
}

export function ProductViewerView({ activeProject, projects = [], autoReloadKey = 0 }: ProductViewerProps) {
  const [deletedSlugs, setDeletedSlugs] = useState<string[]>([]);
  const sortedProjects = useMemo(
    () =>
      [...projects]
        .filter((p) => !deletedSlugs.includes((p.slug || "").toLowerCase()))
        .sort(
          (a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime()
        ),
    [projects, deletedSlugs]
  );

  const [savedUrls, setSavedUrls] = useState<Record<string, string>>(() => loadSavedUrls());

  const getUrlForSlug = (slug?: string) => {
    const key = (slug || "").toLowerCase();
    if (savedUrls[key]) return savedUrls[key];
    const proj = sortedProjects.find((p) => (p.slug || "").toLowerCase() === key);
    const match = proj?.description?.match(/Local UI:\s*(https?:\/\/[^\s|]+)/i);
    if (match?.[1]) return match[1].replace(/\/$/, "");
    return DEFAULT_PROJECT_URLS[key] || "http://localhost:8088";
  };

  const initialSlug = activeProject?.slug || sortedProjects[0]?.slug || "dscvrysrch";
  const [selectedSlug, setSelectedSlug] = useState<string>(initialSlug);
  const [baseUrl, setBaseUrl] = useState<string>(() => getUrlForSlug(initialSlug));
  const [iframeSrc, setIframeSrc] = useState<string>("");
  const [iframeSrcDoc, setIframeSrcDoc] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string>("");
  const [loadingPreview, setLoadingPreview] = useState<boolean>(false);
  const [probeResult, setProbeResult] = useState<string>("");
  const [probing, setProbing] = useState(false);

  async function renderIntoIframe(targetBase: string, path = "/", slugOverride?: string) {
    const clean = targetBase.replace(/\/$/, "");
    const fullUrl = `${clean}${path}`;
    const isHttpsHost = typeof window !== "undefined" && window.location.protocol === "https:";
    const isHttpTarget = /^http:\/\//i.test(clean);
    const effectiveSlug = slugOverride ?? selectedSlug;

    if (isHttpTarget && effectiveSlug) {
      setLoadingPreview(true);
      setPreviewError("");
      await ensureLocalPreviewRunning(effectiveSlug, clean);
    }

    // Chrome/Edge block http:// iframes inside https:// pages (mixed content).
    // Fetch the HTML over CORS and render via srcDoc with a relative-URL fetch shim.
    if (isHttpsHost && isHttpTarget) {
      setLoadingPreview(true);
      setPreviewError("");
      try {
        const res = await fetch(`${fullUrl}?t=${Date.now()}`);
        if (!res.ok) {
          throw new Error(`HTTP ${res.status} from ${fullUrl}`);
        }
        const html = await res.text();
        const shim = `<base href="${clean}/"><script>(function(){var o=window.fetch;window.fetch=function(u,opts){if(typeof u==="string"&&u.startsWith("/"))u="${clean}"+u;return o.call(this,u,opts);};})();</script>`;
        const patched = html.includes("<head>")
          ? html.replace("<head>", `<head>${shim}`)
          : `${shim}${html}`;
        setIframeSrc("");
        setIframeSrcDoc(patched);
      } catch (err) {
        setIframeSrcDoc(null);
        setIframeSrc("");
        setPreviewError(
          `Could not load ${fullUrl}: ${err instanceof Error ? err.message : String(err)}. Make sure the local bridge (localhost:8787) or local service is running.`
        );
      } finally {
        setLoadingPreview(false);
      }
      return;
    }

    setLoadingPreview(false);
    setPreviewError("");
    setIframeSrcDoc(null);
    setIframeSrc(`${fullUrl}?t=${Date.now()}`);
  }

  // Sync when top-bar activeProject changes or when projects finish loading (default to most recent)
  useEffect(() => {
    const targetSlug = activeProject?.slug || sortedProjects[0]?.slug;
    if (!targetSlug) return;
    setSelectedSlug(targetSlug);
    const next = getUrlForSlug(targetSlug);
    setBaseUrl(next);
    setProbeResult("");
    void renderIntoIframe(next, "/", targetSlug);
  }, [activeProject?.id, activeProject?.slug, sortedProjects.length]);

  useEffect(() => {
    if (!autoReloadKey) return;
    setProbeResult("");
    void renderIntoIframe(baseUrl, "/", selectedSlug);
  }, [autoReloadKey]);

  function selectProjectTab(project: Project) {
    setSelectedSlug(project.slug);
    const next = getUrlForSlug(project.slug);
    setBaseUrl(next);
    setProbeResult("");
    void renderIntoIframe(next, "/", project.slug);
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
      await ensureLocalPreviewRunning(selectedSlug, baseUrl);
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
    void renderIntoIframe(baseUrl, path, selectedSlug);
  }

  async function handleDeleteProject() {
    const slug = (selectedSlug || "").trim();
    if (!slug) return;
    if (!window.confirm(`Delete project "${slug}" (stops preview and removes workspace files)?`)) {
      return;
    }
    try {
      const res = await fetch(`${BRIDGE_URL}/projects/${encodeURIComponent(slug)}`, {
        method: "DELETE",
      });
      if (!res.ok) {
        const msg = await res.text();
        setProbeResult(`Delete failed (HTTP ${res.status}): ${msg}`);
        return;
      }
      const nextDeleted = [...deletedSlugs, slug.toLowerCase()];
      setDeletedSlugs(nextDeleted);
      setIframeSrc("");
      setIframeSrcDoc(null);
      setProbeResult(`Deleted project "${slug}" cleanly.`);
      const remaining = sortedProjects.filter((p) => (p.slug || "").toLowerCase() !== slug.toLowerCase());
      if (remaining[0]) {
        selectProjectTab(remaining[0]);
      }
    } catch (err) {
      setProbeResult(`Could not delete "${slug}": ${err instanceof Error ? err.message : String(err)}`);
    }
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

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 14 }}>
          <span style={{ fontSize: 12, opacity: 0.7 }}>Quick Launch:</span>
          {[
            { label: "PulseFocus", url: "http://localhost:5173" },
            { label: "FieldNotes", url: "http://localhost:5174" },
          ].map((app) => (
            <button
              key={app.url}
              type="button"
              className={baseUrl === app.url ? "btn btn-primary" : "btn"}
              onClick={() => {
                setBaseUrl(app.url);
                setProbeResult("");
                void renderIntoIframe(app.url, "/");
              }}
            >
              <span>{app.label}</span>
              <span style={{ opacity: 0.75, fontSize: 11, fontFamily: "monospace" }}>
                {app.url.replace(/^https?:\/\//, "")}
              </span>
            </button>
          ))}
        </div>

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
          <button
            type="button"
            className="btn"
            style={{ color: "#f87171", borderColor: "rgba(248,113,113,0.4)" }}
            onClick={() => void handleDeleteProject()}
            title={`Delete ${selectedSlug}`}
          >
            <Trash2 size={14} /> Delete Project
          </button>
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

      <div className="card" style={{ padding: 0, overflow: "hidden", height: "68vh", position: "relative" }}>
        {loadingPreview && (
          <div style={{ padding: 24, fontSize: 13, opacity: 0.8 }}>Loading live UI from {baseUrl}...</div>
        )}
        {previewError && (
          <div style={{ padding: 24, fontSize: 13, color: "#f87171" }}>{previewError}</div>
        )}
        {!loadingPreview && !previewError && (
          <iframe
            title="Built Product Preview"
            src={iframeSrcDoc ? undefined : iframeSrc}
            srcDoc={iframeSrcDoc ?? undefined}
            style={{ width: "100%", height: "100%", border: "none", background: "#0b0d12" }}
          />
        )}
      </div>
    </div>
  );
}
