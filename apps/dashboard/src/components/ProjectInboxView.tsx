import { useEffect, useState } from "react";
import { FileText, Play, Square, Trash2, Upload } from "lucide-react";

interface InboxFile {
  name: string;
  size: number;
  content: string;
}

interface RunnerStatus {
  running: boolean;
  total_prs: number;
  completed_prs: string[];
  current_pr: string | null;
  catalog_capabilities?: number;
  catalog_verified_l3?: number;
  logs: string[];
}

const BRIDGE = "http://localhost:8787";

export function ProjectInboxView() {
  const [roadmap, setRoadmap] = useState<InboxFile[]>([]);
  const [prs, setPrs] = useState<InboxFile[]>([]);
  const [selected, setSelected] = useState<{ folder: string; file: InboxFile } | null>(null);
  const [statusMsg, setStatusMsg] = useState("");
  const [dragTarget, setDragTarget] = useState<"roadmap" | "prs" | null>(null);
  const [runner, setRunner] = useState<RunnerStatus | null>(null);

  async function refreshStatus() {
    try {
      const res = await fetch(`${BRIDGE}/inbox/status`);
      if (res.ok) setRunner(await res.json());
    } catch {
      // ignore if bridge offline
    }
  }

  async function handleGo() {
    setStatusMsg("Launching ENVIOR Autonomous PR Builder...");
    try {
      const res = await fetch(`${BRIDGE}/inbox/go`, { method: "POST" });
      const data = await res.json();
      setStatusMsg(`Autonomous Runner: ${data.status} (PID ${data.pid ?? "-"})`);
      await refreshStatus();
    } catch {
      setStatusMsg("Could not reach local bridge at http://localhost:8787");
    }
  }

  async function handleStop() {
    await fetch(`${BRIDGE}/inbox/stop`, { method: "POST" });
    setStatusMsg("Autonomous Runner stopped.");
    await refreshStatus();
  }

  async function refresh() {
    try {
      const res = await fetch(`${BRIDGE}/inbox/list`);
      const data = await res.json();
      setRoadmap(data.roadmap || []);
      setPrs(data.prs || []);
    } catch {
      setStatusMsg("Local bridge not reachable at http://localhost:8787");
    }
  }

  useEffect(() => {
    void refresh();
    void refreshStatus();
    const id = setInterval(() => void refreshStatus(), 4000);
    return () => clearInterval(id);
  }, []);

  async function uploadFiles(folder: "roadmap" | "prs", fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    let count = 0;
    for (const f of Array.from(fileList)) {
      const content = await f.text();
      const res = await fetch(`${BRIDGE}/inbox/upload`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ folder, filename: f.name, content }),
      });
      if (res.ok) count += 1;
    }
    setStatusMsg(`Saved ${count} file(s) to project-inbox/${folder}/`);
    await refresh();
  }

  async function removeFile(folder: "roadmap" | "prs", name: string) {
    await fetch(`${BRIDGE}/inbox/${folder}/${encodeURIComponent(name)}`, { method: "DELETE" });
    if (selected?.file.name === name) setSelected(null);
    await refresh();
  }

  function renderDropZone(folder: "roadmap" | "prs", title: string, subtitle: string, files: InboxFile[]) {
    const active = dragTarget === folder;
    return (
      <div className="card" style={{ padding: 20, flex: 1, minWidth: 320 }}>
        <h3 style={{ margin: "0 0 6px 0" }}>{title}</h3>
        <p style={{ margin: "0 0 12px 0", fontSize: 12.5, opacity: 0.72 }}>{subtitle}</p>
        <label
          onDragOver={(e) => {
            e.preventDefault();
            setDragTarget(folder);
          }}
          onDragLeave={() => setDragTarget(null)}
          onDrop={(e) => {
            e.preventDefault();
            setDragTarget(null);
            void uploadFiles(folder, e.dataTransfer.files);
          }}
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 8,
            padding: "24px 16px",
            borderRadius: 10,
            border: `2px dashed ${active ? "#6b4c35" : "var(--border)"}`,
            background: active ? "rgba(107, 76, 53, 0.08)" : "transparent",
            cursor: "pointer",
            marginBottom: 14,
          }}
        >
          <Upload size={22} />
          <span style={{ fontSize: 13, fontWeight: 600 }}>Drag &amp; drop .md files here or click to browse</span>
          <input
            type="file"
            accept=".md,.txt"
            multiple
            style={{ display: "none" }}
            onChange={(e) => void uploadFiles(folder, e.target.files)}
          />
        </label>

        {files.length === 0 ? (
          <div style={{ fontSize: 12.5, opacity: 0.6 }}>No files dropped yet.</div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {files.map((f) => (
              <div
                key={f.name}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  padding: "8px 10px",
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  cursor: "pointer",
                }}
                onClick={() => setSelected({ folder, file: f })}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, fontWeight: 500 }}>
                  <FileText size={14} /> {f.name}
                </div>
                <button
                  className="btn-secondary"
                  style={{ padding: "4px 8px" }}
                  onClick={(e) => {
                    e.stopPropagation();
                    void removeFile(folder, f.name);
                  }}
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ padding: 18 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
          <div>
            <h2 style={{ margin: "0 0 6px 0" }}>Project Inbox — Roadmap &amp; PR Drop Zone</h2>
            <p style={{ margin: 0, fontSize: 13, opacity: 0.75 }}>
              Drop your <code>.md</code> roadmap and PR spec files below, then hit <b>GO</b> to let ENVIOR build every PR autonomously using its reuse-first catalog.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button
              className="btn-primary"
              onClick={() => void handleGo()}
              disabled={Boolean(runner?.running)}
              style={{ padding: "10px 20px", fontSize: 14, fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 8 }}
            >
              <Play size={16} /> {runner?.running ? "Running Autonomous Build..." : "GO — Build Project Autonomously"}
            </button>
            {runner?.running && (
              <button className="btn-secondary" onClick={() => void handleStop()} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Square size={14} /> Stop
              </button>
            )}
          </div>
        </div>
        {statusMsg && <div style={{ marginTop: 10, fontSize: 12.5, fontWeight: 600, color: "#6b4c35" }}>{statusMsg}</div>}
        {runner && (runner.total_prs > 0 || runner.logs.length > 0) && (
          <div style={{ marginTop: 14, padding: 12, borderRadius: 8, background: "#161412", color: "#f7f5f2", fontSize: 12 }}>
            <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 8, color: "#c6956e", fontWeight: 600 }}>
              <span>Status: {runner.running ? "RUNNING" : "IDLE"}</span>
              <span>Progress: {runner.completed_prs.length} / {runner.total_prs} PRs</span>
              {runner.current_pr && <span>Current: {runner.current_pr}</span>}
            </div>
            <pre style={{ margin: 0, maxHeight: 160, overflowY: "auto", whiteSpace: "pre-wrap" }}>
              {runner.logs.slice(-12).join("\n")}
            </pre>
          </div>
        )}
      </div>

      <div style={{ display: "flex", gap: 16, flexWrap: "wrap" }}>
        {renderDropZone("roadmap", "Roadmap, Goal & Mission (.md)", "Saved to C:\\Users\\miles\\ENVIOR\\project-inbox\\roadmap", roadmap)}
        {renderDropZone("prs", "PR & Feature Specs (.md)", "Saved to C:\\Users\\miles\\ENVIOR\\project-inbox\\prs", prs)}
      </div>

      {selected && (
        <div className="card" style={{ padding: 18 }}>
          <h3 style={{ margin: "0 0 10px 0" }}>
            Preview: {selected.folder}/{selected.file.name}
          </h3>
          <pre
            style={{
              margin: 0,
              padding: 14,
              borderRadius: 8,
              background: "#161412",
              color: "#f7f5f2",
              fontSize: 12.5,
              maxHeight: "40vh",
              overflowY: "auto",
              whiteSpace: "pre-wrap",
            }}
          >
            {selected.file.content}
          </pre>
        </div>
      )}
    </div>
  );
}
