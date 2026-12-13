import { useState } from "react";
import { Cpu, Download, Play } from "lucide-react";

export function AssemblyFloorView() {
  const [projectName, setProjectName] = useState("new-foundry-system");
  const [requirements, setRequirements] = useState(
    "Build a FastAPI service with JWT auth, structured LLM outputs, and vector search."
  );
  const [backend, setBackend] = useState("python");
  const [manifest, setManifest] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);

  async function analyzeArchitecture() {
    setLoading(true);
    try {
      const capsRes = await fetch("/api/v1/capabilities");
      const caps = capsRes.ok ? await capsRes.json() : [];
      const token = localStorage.getItem("envior_api_token") || "";
      const res = await fetch("/api/v1/compositions/plan", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          project_name: projectName,
          requirements,
          target_stack: { backend, frontend: "typescript" },
          candidates: caps,
        }),
      });
      setManifest(await res.json());
    } finally {
      setLoading(false);
    }
  }

  function exportManifest() {
    if (!manifest) return;
    const blob = new Blob([JSON.stringify(manifest, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${projectName}.composition.manifest.json`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ padding: 20 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
          <Cpu size={18} />
          <h2 style={{ margin: 0 }}>Assembly Floor — Architecture Composer</h2>
        </div>
        <p style={{ margin: "0 0 14px 0", fontSize: 13, opacity: 0.72 }}>
          Compose a system from verified Intelligence Library capabilities and run live compatibility analysis.
        </p>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 180px", gap: 10, marginBottom: 10 }}>
          <input
            value={projectName}
            onChange={(e) => setProjectName(e.target.value)}
            placeholder="Project slug"
            style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-canvas)", color: "var(--text-primary)" }}
          />
          <select
            value={backend}
            onChange={(e) => setBackend(e.target.value)}
            style={{ padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-canvas)", color: "var(--text-primary)" }}
          >
            <option value="python">Python (FastAPI)</option>
            <option value="typescript">TypeScript (Node)</option>
          </select>
        </div>
        <textarea
          rows={3}
          value={requirements}
          onChange={(e) => setRequirements(e.target.value)}
          style={{ width: "100%", padding: "10px 12px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-canvas)", color: "var(--text-primary)", marginBottom: 12 }}
        />
        <div style={{ display: "flex", gap: 8 }}>
          <button className="btn-primary" onClick={() => void analyzeArchitecture()} disabled={loading}>
            <Play size={14} style={{ marginRight: 6 }} /> {loading ? "Analyzing..." : "Analyze Architecture"}
          </button>
          {manifest && (
            <button className="btn-secondary" onClick={exportManifest}>
              <Download size={14} style={{ marginRight: 6 }} /> Export Manifest JSON
            </button>
          )}
        </div>
      </div>

      {manifest && (
        <div className="card" style={{ padding: 18 }}>
          <h3 style={{ margin: "0 0 10px 0" }}>Composition Manifest Output</h3>
          <pre style={{ margin: 0, padding: 14, borderRadius: 8, background: "#0b0c0e", color: "#e2e8f0", fontSize: 12, maxHeight: "46vh", overflowY: "auto" }}>
            {JSON.stringify(manifest, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}
