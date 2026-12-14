import { useEffect, useRef, useState } from "react";
import { Bot, Send, ShieldAlert, Sparkles, X } from "lucide-react";
import { askAssistant, type AssistantResponse, type Project } from "../api/client";

const QUICK_PROMPTS = [
  "Analyze latest deployment and identify untested workflows",
  "Review open security findings and recommend remediation order",
  "Recommend chaos simulations before approving release",
];

export function AssistantDrawer({
  open,
  onClose,
  projects,
  activeProjectId,
}: {
  open: boolean;
  onClose: () => void;
  projects: Project[];
  activeProjectId: string;
}) {
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AssistantResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (open) {
      previousFocusRef.current = document.activeElement as HTMLElement | null;
      const onKeyDown = (e: KeyboardEvent) => {
        if (e.key === "Escape") onClose();
      };
      window.addEventListener("keydown", onKeyDown);
      return () => window.removeEventListener("keydown", onKeyDown);
    } else if (previousFocusRef.current) {
      previousFocusRef.current.focus();
      previousFocusRef.current = null;
    }
  }, [open, onClose]);

  if (!open) return null;

  const activeProject = projects.find((p) => p.id === activeProjectId);

  const runPrompt = async (text: string) => {
    if (!text.trim()) return;
    setLoading(true);
    setErr(null);
    try {
      const res = await askAssistant({
        project_id: activeProjectId || null,
        prompt: text.trim(),
      });
      setResult(res);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Assistant request failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <div
        className="drawer-panel"
        role="dialog"
        aria-modal="true"
        aria-label="AI Lab Assistant"
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Bot size={18} color="var(--accent)" />
            <strong>AI Lab Assistant</strong>
          </div>
          <button className="btn btn-sm" onClick={onClose} aria-label="Close assistant">
            <X size={14} />
          </button>
        </div>

        <div style={{ fontSize: 12, color: "var(--text-secondary)", background: "var(--bg-surface)", padding: 10, borderRadius: 8, border: "1px solid var(--border-subtle)" }}>
          Context scope:{" "}
          <strong style={{ color: "var(--text-primary)" }}>
            {activeProject ? activeProject.name : "All Workspace Projects"}
          </strong>
          <div style={{ marginTop: 4, color: "var(--text-muted)" }}>
            Read-only telemetry analysis. Never mutates infrastructure without your approval.
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <span style={{ fontSize: 11, color: "var(--text-muted)", fontWeight: 600 }}>SUGGESTED PROMPTS</span>
          {QUICK_PROMPTS.map((q) => (
            <button
              key={q}
              type="button"
              className="btn"
              style={{ justifyContent: "flex-start", textAlign: "left", fontSize: 12 }}
              onClick={() => {
                setPrompt(q);
                void runPrompt(q);
              }}
            >
              <Sparkles size={13} color="var(--accent)" /> {q}
            </button>
          ))}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void runPrompt(prompt);
          }}
          style={{ display: "flex", gap: 8 }}
        >
          <input
            className="input"
            style={{ flex: 1 }}
            placeholder="Ask about tests, security, or readiness..."
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={loading}>
            <Send size={14} /> {loading ? "..." : "Ask"}
          </button>
        </form>

        {err && <div className="badge badge-rose">{err}</div>}

        {result && (
          <div className="card" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong style={{ fontSize: 13 }}>Telemetry Analysis</strong>
              <span
                className={`badge ${
                  result.risk_level === "HIGH"
                    ? "badge-rose"
                    : result.risk_level === "MEDIUM"
                      ? "badge-amber"
                      : "badge-emerald"
                }`}
              >
                <ShieldAlert size={11} /> Risk: {result.risk_level}
              </span>
            </div>
            <p style={{ margin: 0, fontSize: 13, lineHeight: 1.55, color: "var(--text-secondary)", whiteSpace: "pre-line" }}>
              {result.analysis}
            </p>
            <div>
              <strong style={{ fontSize: 12, color: "var(--text-primary)" }}>Recommended Next Steps (Approval Required):</strong>
              <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 12.5, color: "var(--text-secondary)", lineHeight: 1.6 }}>
                {result.recommended_actions.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
