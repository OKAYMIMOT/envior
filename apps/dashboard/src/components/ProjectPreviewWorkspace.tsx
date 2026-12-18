import { useCallback, useEffect, useState } from "react";
import { API_BASE } from "../api/client";

export interface PreviewActionCapability {
  action: "refresh" | "restart" | "recheck_health";
  supported: boolean;
  reason?: string | null;
}

export interface PreviewRuntimeError {
  error_id: string;
  timestamp: string;
  severity: string;
  source: string;
  message: string;
  http_status?: number | null;
}

export interface PreviewWorkspaceData {
  project_id: string;
  project_name: string;
  experience_mode: "guided" | "builder" | "expert";
  environment_kind: string;
  environment_label: string;
  preview_url?: string | null;
  is_live_iframe_eligible: boolean;
  connection_status: "connected" | "connecting" | "degraded" | "simulated" | "unavailable";
  data_mode: "synthetic" | "test" | "staging" | "production";
  sensitive_data_guard_active: boolean;
  synthetic_records_enforced: boolean;
  auth_context: {
    actor_label: string;
    role: string;
    auth_scheme: string;
    is_authenticated: boolean;
    synthetic_identity: boolean;
    scopes: string[];
  };
  build_info: {
    build_id: string;
    version: string;
    commit_sha?: string | null;
    last_successful_build_id?: string | null;
    last_successful_at?: string | null;
  };
  runtime_health: "healthy" | "degraded" | "unhealthy" | "unknown" | "not_running";
  runtime_errors: PreviewRuntimeError[];
  viewport: {
    preset: "desktop" | "tablet" | "mobile" | "custom";
    width_px: number;
    height_px: number;
    orientation: "landscape" | "portrait";
    scale: number;
  };
  supported_actions: PreviewActionCapability[];
  simulated: boolean;
  warning_banner?: string | null;
  last_refreshed_at?: string | null;
}

interface Props {
  projectId: string;
  mode?: "guided" | "builder" | "expert";
  onNotify?: (msg: string) => void;
  onError?: (msg: string) => void;
}

export function ProjectPreviewWorkspace({
  projectId,
  mode = "builder",
  onNotify,
  onError,
}: Props) {
  const [preview, setPreview] = useState<PreviewWorkspaceData | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [iframeKey, setIframeKey] = useState(0);

  const loadPreview = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/preview/projects/${encodeURIComponent(projectId)}?mode=${encodeURIComponent(mode)}`
      );
      if (!res.ok) {
        throw new Error(`Failed to load preview (${res.status})`);
      }
      const data = (await res.json()) as PreviewWorkspaceData;
      setPreview(data);
    } catch (err) {
      onError?.(String(err));
    } finally {
      setLoading(false);
    }
  }, [projectId, mode, onError]);

  useEffect(() => {
    void loadPreview();
  }, [loadPreview]);

  const setViewport = async (preset: "desktop" | "tablet" | "mobile") => {
    setBusyAction(preset);
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/preview/projects/${encodeURIComponent(projectId)}/viewport`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ preset }),
        }
      );
      if (!res.ok) {
        throw new Error(`Viewport update failed (${res.status})`);
      }
      await loadPreview();
    } catch (err) {
      onError?.(String(err));
    } finally {
      setBusyAction(null);
    }
  };

  const triggerAction = async (action: "refresh" | "restart" | "recheck_health") => {
    setBusyAction(action);
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/preview/projects/${encodeURIComponent(projectId)}/actions`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, actor: "dashboard-user" }),
        }
      );
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Action '${action}' failed (${res.status})`);
      }
      const updated = (await res.json()) as PreviewWorkspaceData;
      setPreview(updated);
      if (action === "refresh" || action === "restart") {
        setIframeKey((k) => k + 1);
      }
      onNotify?.(`Preview action '${action}' completed.`);
    } catch (err) {
      onError?.(String(err));
    } finally {
      setBusyAction(null);
    }
  };

  if (loading && !preview) {
    return (
      <div className="card" style={{ padding: 18 }}>
        Loading preview workspace...
      </div>
    );
  }

  if (!preview) {
    return (
      <div className="card" style={{ padding: 18 }}>
        Preview state unavailable for project {projectId}.
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div
        className="card"
        style={{
          padding: 18,
          display: "flex",
          flexWrap: "wrap",
          justifyContent: "space-between",
          alignItems: "center",
          gap: 12,
        }}
      >
        <div>
          <h2 style={{ margin: 0, fontSize: 16 }}>Preview — {preview.project_name}</h2>
          <div style={{ fontSize: 12, color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>
            {preview.environment_label} · {preview.preview_url || "No active URL"}
          </div>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <span className="badge">Connection: {preview.connection_status}</span>
          <span className="badge">Health: {preview.runtime_health}</span>
          <span className="badge">
            Data: {preview.data_mode}
            {preview.synthetic_records_enforced ? " (synthetic guard)" : ""}
          </span>
        </div>
      </div>

      {preview.warning_banner && (
        <div
          role="alert"
          style={{
            padding: "12px 14px",
            borderRadius: 10,
            border: "1px solid var(--amber)",
            background: "rgba(217, 119, 6, 0.12)",
            fontSize: 13,
          }}
        >
          <strong>Notice:</strong> {preview.warning_banner}
        </div>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
          gap: 12,
        }}
      >
        <div className="card" style={{ padding: 14 }}>
          <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>BUILD &amp; VERSION</div>
          <div style={{ fontFamily: "var(--font-mono)", fontSize: 12, marginTop: 4 }}>
            {preview.build_info.build_id} ({preview.build_info.version})
          </div>
          <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
            Last successful: {preview.build_info.last_successful_build_id || "none"}
          </div>
        </div>
        <div className="card" style={{ padding: 14 }}>
          <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>AUTH CONTEXT</div>
          <div style={{ fontSize: 13, marginTop: 4 }}>
            {preview.auth_context.actor_label} ({preview.auth_context.role})
          </div>
          <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
            {preview.auth_context.auth_scheme}
          </div>
        </div>
        <div className="card" style={{ padding: 14 }}>
          <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>DATA PROTECTION</div>
          <div style={{ fontSize: 13, marginTop: 4 }}>
            {preview.synthetic_records_enforced
              ? "Synthetic records enforced"
              : "Explicitly authorized non-synthetic"}
          </div>
        </div>
      </div>

      <div className="card" style={{ padding: 18 }}>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 10,
            marginBottom: 14,
          }}
        >
          <div style={{ display: "flex", gap: 8 }}>
            {(["desktop", "tablet", "mobile"] as const).map((preset) => (
              <button
                key={preset}
                type="button"
                disabled={busyAction !== null}
                onClick={() => void setViewport(preset)}
                style={{
                  background:
                    preview.viewport.preset === preset ? "var(--accent)" : "var(--bg-elevated)",
                  color: "var(--text-primary)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 8,
                  padding: "6px 12px",
                  fontSize: 12,
                  cursor: "pointer",
                }}
              >
                {preset.charAt(0).toUpperCase() + preset.slice(1)}
              </button>
            ))}
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", fontFamily: "var(--font-mono)" }}>
            {preview.viewport.width_px}x{preview.viewport.height_px} ({preview.viewport.orientation})
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            {preview.supported_actions.map((cap) => (
              <button
                key={cap.action}
                type="button"
                disabled={!cap.supported || busyAction !== null}
                title={cap.reason || undefined}
                onClick={() => void triggerAction(cap.action)}
                style={{
                  background: "var(--bg-elevated)",
                  color: "var(--text-primary)",
                  border: "1px solid var(--border-subtle)",
                  borderRadius: 8,
                  padding: "6px 12px",
                  fontSize: 12,
                  opacity: cap.supported ? 1 : 0.45,
                  cursor: cap.supported ? "pointer" : "not-allowed",
                }}
              >
                {cap.action.replace("_", " ")}
              </button>
            ))}
          </div>
        </div>

        {preview.is_live_iframe_eligible && preview.preview_url ? (
          <div style={{ maxWidth: preview.viewport.width_px, margin: "0 auto" }}>
            <iframe
              key={iframeKey}
              src={preview.preview_url}
              title={`Live preview of ${preview.project_name}`}
              sandbox="allow-scripts allow-same-origin allow-forms"
              style={{
                width: "100%",
                height: Math.min(preview.viewport.height_px, 680),
                border: "1px solid var(--border-subtle)",
                borderRadius: 8,
                background: "#ffffff",
              }}
            />
          </div>
        ) : (
          <div
            style={{
              padding: "40px 20px",
              textAlign: "center",
              borderRadius: 10,
              border: "1px dashed var(--border-subtle)",
              background: "var(--bg-elevated)",
            }}
          >
            <div style={{ fontWeight: 600, marginBottom: 6 }}>Live Application Surface Not Active</div>
            <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>
              {preview.warning_banner || "No live preview runtime is connected."}
            </div>
          </div>
        )}
      </div>

      <div className="card" style={{ padding: 18 }}>
        <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 8 }}>
          Runtime Errors ({preview.runtime_errors.length})
        </div>
        {preview.runtime_errors.length === 0 ? (
          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>No runtime errors reported.</div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {preview.runtime_errors.map((err) => (
              <div
                key={err.error_id}
                style={{
                  padding: "8px 10px",
                  borderRadius: 8,
                  background: "var(--bg-elevated)",
                  border: "1px solid var(--border-subtle)",
                  fontSize: 12,
                }}
              >
                <span style={{ color: "var(--rose)", fontFamily: "var(--font-mono)" }}>
                  [{err.severity.toUpperCase()}]
                </span>{" "}
                <span style={{ fontFamily: "var(--font-mono)" }}>{err.source}</span> — {err.message}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
