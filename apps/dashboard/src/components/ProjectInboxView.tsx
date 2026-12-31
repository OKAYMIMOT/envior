import { useEffect, useRef, useState } from "react";
import { FileText, Play, Square, Trash2, Upload } from "lucide-react";
import { API_BASE } from "../api/client";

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
  preview_url?: string;
  catalog_capabilities?: number;
  catalog_verified_l3?: number;
  logs: string[];
}

const API_INBOX = `${API_BASE}/api/v1/inbox`;

async function inboxFetch(path: string, init?: RequestInit): Promise<Response> {
  return fetch(`${API_INBOX}${path}`, init);
}

function extractDroppedFiles(dataTransfer: DataTransfer | null): File[] {
  if (!dataTransfer) return [];
  const files: File[] = [];
  if (dataTransfer.files && dataTransfer.files.length > 0) {
    for (const f of Array.from(dataTransfer.files)) {
      files.push(f);
    }
  } else if (dataTransfer.items && dataTransfer.items.length > 0) {
    for (const item of Array.from(dataTransfer.items)) {
      if (item.kind === "file") {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
  }
  return files;
}

export function ProjectInboxView() {
  const [roadmap, setRoadmap] = useState<InboxFile[]>([]);
  const [prs, setPrs] = useState<InboxFile[]>([]);
  const [selected, setSelected] = useState<{ folder: string; file: InboxFile } | null>(null);
  const [statusMsg, setStatusMsg] = useState("");
  const [dragTarget, setDragTarget] = useState<"roadmap" | "prs" | null>(null);
  const [runner, setRunner] = useState<RunnerStatus | null>(null);
  const wasRunningRef = useRef(false);

  async function refreshStatus() {
    try {
      const res = await inboxFetch("/status");
      if (res.ok) {
        const data = (await res.json()) as RunnerStatus;
        if (wasRunningRef.current && !data.running) {
          void refresh();
          if (data.completed_prs.length > 0 && data.preview_url) {
            window.open(data.preview_url, "_blank", "noopener,noreferrer");
          }
        }
        wasRunningRef.current = data.running;
        setRunner(data);
      }
    } catch {
      // ignore if offline
    }
  }

  async function handleGo() {
    setStatusMsg("Launching ENVIOR Autonomous PR Builder...");
    try {
      const res = await inboxFetch("/go", { method: "POST" });
      const data = await res.json();
      setStatusMsg(`Autonomous Runner: ${data.status} (PID ${data.pid ?? "-"})`);
      await refreshStatus();
    } catch {
      setStatusMsg("Could not reach control-plane inbox API (/api/v1/inbox/go).");
    }
  }

  async function handleStop() {
    await inboxFetch("/stop", { method: "POST" });
    setStatusMsg("Autonomous Runner stopped.");
    await refreshStatus();
  }

  async function autoPopulateTopDiscovery() {
    setStatusMsg("Loading highest-impact Discovery project...");
    try {
      const res = await inboxFetch("/auto-populate", { method: "POST" });
      if (res.ok) {
        const data = (await res.json()) as { project?: string; impact_score?: number };
        setStatusMsg(`Auto-loaded top Discovery project: ${data.project ?? "AtlasDesk"} (Impact ${data.impact_score ?? 98}/100)`);
        await refresh();
      }
    } catch {
      setStatusMsg("Could not reach control-plane inbox API (/api/v1/inbox/auto-populate).");
    }
  }

  async function refresh() {
    try {
      const res = await inboxFetch("/list");
      if (!res.ok) {
        setStatusMsg("Inbox ready — drop or browse for your .md / .med files below.");
        return;
      }
      const data = await res.json();
      const rm = data.roadmap || [];
      const pr = data.prs || [];
      setRoadmap(rm);
      setPrs(pr);
      setStatusMsg("");
    } catch {
      setStatusMsg("Inbox ready — drop or browse for your .md / .med files below.");
    }
  }

  useEffect(() => {
    void refresh();
    void refreshStatus();
    const id = setInterval(() => void refreshStatus(), 4000);
    const preventBrowserDrop = (e: DragEvent) => {
      e.preventDefault();
    };
    window.addEventListener("dragover", preventBrowserDrop);
    window.addEventListener("drop", preventBrowserDrop);
    return () => {
      clearInterval(id);
      window.removeEventListener("dragover", preventBrowserDrop);
      window.removeEventListener("drop", preventBrowserDrop);
    };
  }, []);

  async function uploadFiles(folder: "roadmap" | "prs", fileList: FileList | File[] | null) {
    if (!fileList || fileList.length === 0) return;
    let count = 0;
    const errors: string[] = [];
    setStatusMsg(`Uploading ${fileList.length} file(s) to project-inbox/${folder}/...`);
    try {
      for (const f of Array.from(fileList)) {
        const content = await f.text();
        const res = await inboxFetch("/upload", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ folder, filename: f.name, content }),
        });
        if (res.ok) {
          count += 1;
        } else {
          const detail = await res.text().catch(() => res.statusText);
          errors.push(`${f.name}: ${detail || res.status}`);
        }
      }
      if (errors.length > 0) {
        setStatusMsg(`Saved ${count} file(s); failed: ${errors.join("; ")}`);
      } else {
        setStatusMsg(`Saved ${count} file(s) to project-inbox/${folder}/`);
      }
      await refresh();
    } catch {
      setStatusMsg("Upload failed — could not reach control-plane API (/api/v1/inbox/upload).");
    }
  }

  async function removeFile(folder: "roadmap" | "prs", name: string) {
    await inboxFetch(`/${folder}/${encodeURIComponent(name)}`, { method: "DELETE" });
    if (selected?.file.name === name) setSelected(null);
    await refresh();
  }

  function renderDropZone(folder: "roadmap" | "prs", title: string, subtitle: string, files: InboxFile[]) {
    const active = dragTarget === folder;
    const handleDragEnter = (e: React.DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = "copy";
      setDragTarget(folder);
    };
    const handleDragOver = (e: React.DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = "copy";
      if (dragTarget !== folder) setDragTarget(folder);
    };
    const handleDragLeave = (e: React.DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
        setDragTarget(null);
      }
    };
    const handleDrop = (e: React.DragEvent) => {
      e.preventDefault();
      e.stopPropagation();
      setDragTarget(null);
      const dropped = extractDroppedFiles(e.dataTransfer);
      if (dropped.length > 0) {
        void uploadFiles(folder, dropped);
      } else {
        setStatusMsg("No files detected in drop payload — try dragging a file from File Explorer or clicking to browse.");
      }
    };
    return (
      <div
        className="card"
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        style={{
          padding: 20,
          flex: 1,
          minWidth: 320,
          outline: active ? "2px solid #6b4c35" : "none",
          transition: "outline 0.12s ease",
        }}
      >
        <h3 style={{ margin: "0 0 6px 0" }}>{title}</h3>
        <p style={{ margin: "0 0 12px 0", fontSize: 12.5, opacity: 0.72 }}>{subtitle}</p>
        <label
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
          <span style={{ fontSize: 13, fontWeight: 600 }}>Drag &amp; drop files here or click to browse</span>
          <input
            type="file"
            accept=".md,.med,.txt,.json,.yaml,.yml,.csv,.html,.xml,text/*"
            multiple
            style={{ display: "none" }}
            onChange={(e) => {
              void uploadFiles(folder, e.target.files);
              e.target.value = "";
            }}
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
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => void autoPopulateTopDiscovery()}
              disabled={Boolean(runner?.running)}
              style={{ padding: "10px 14px", fontSize: 13, fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              + Generate Fresh Discovery PR &amp; Roadmap
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={() => void handleGo()}
              disabled={Boolean(runner?.running)}
              style={{ padding: "10px 20px", fontSize: 14, fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 8 }}
            >
              <Play size={16} /> {runner?.running ? "Running Autonomous Build..." : "GO — Build & Grow Knowledge Library"}
            </button>
            {runner?.running && (
              <button className="btn-secondary" onClick={() => void handleStop()} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Square size={14} /> Stop
              </button>
            )}
            {runner?.preview_url && (
              <a
                href={runner.preview_url}
                target="_blank"
                rel="noopener noreferrer"
                className="btn-secondary"
                style={{ padding: "10px 14px", fontSize: 13, fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 6, textDecoration: "none" }}
              >
                Open Live Preview
              </a>
            )}
          </div>
        </div>
        {statusMsg && <div style={{ marginTop: 10, fontSize: 12.5, fontWeight: 600, color: "#6b4c35" }}>{statusMsg}</div>}
        {runner && (runner.total_prs > 0 || runner.logs.length > 0) && (
          <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 12 }}>
            {/* Visual Pipeline Stepper */}
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
              {[
                { label: "1. Inbox Spec", done: true },
                { label: "2. ENVIOR L3 Reuse", done: (runner.catalog_verified_l3 ?? 0) > 0 },
                { label: "3. Autonomous Build", active: runner.running, done: !runner.running && runner.completed_prs.length === runner.total_prs && runner.total_prs > 0 },
                { label: "4. Pytest & Security", active: runner.running, done: runner.completed_prs.length > 0 },
                { label: "5. Git Push to Main", done: runner.completed_prs.length > 0 },
              ].map((step) => (
                <div
                  key={step.label}
                  style={{
                    padding: "10px 12px",
                    borderRadius: 10,
                    border: `1px solid ${step.active ? "#b07d56" : step.done ? "#2f855a" : "var(--border)"}`,
                    background: step.active ? "rgba(176,125,86,0.12)" : step.done ? "rgba(47,133,90,0.08)" : "transparent",
                    fontSize: 12,
                    fontWeight: 600,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <span>{step.label}</span>
                  <span>{step.active ? "●" : step.done ? "✓" : "○"}</span>
                </div>
              ))}
            </div>

            {/* Progress Bar + Live Metrics */}
            <div style={{ padding: 14, borderRadius: 10, background: "#161412", color: "#f7f5f2", fontSize: 12.5 }}>
              <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, marginBottom: 8 }}>
                <span style={{ color: runner.running ? "#4ade80" : "#f87171", fontWeight: 700 }}>
                  ● {runner.running ? "RUNNING" : "IDLE"}
                </span>
                <span style={{ color: "#c6956e", fontWeight: 700 }}>
                  {runner.completed_prs.length} / {runner.total_prs} PRs ({runner.total_prs ? Math.round((runner.completed_prs.length / runner.total_prs) * 100) : 0}%)
                </span>
                <span>Current: <b>{runner.current_pr || "None"}</b></span>
              </div>
              <div style={{ height: 8, borderRadius: 999, background: "#2e2925", overflow: "hidden", marginBottom: 10 }}>
                <div
                  style={{
                    height: "100%",
                    width: `${runner.total_prs ? Math.round((runner.completed_prs.length / runner.total_prs) * 100) : 0}%`,
                    background: "linear-gradient(90deg, #b07d56, #4ade80)",
                    transition: "width 0.4s ease",
                  }}
                />
              </div>
              <pre style={{ margin: 0, maxHeight: 170, overflowY: "auto", whiteSpace: "pre-wrap", fontSize: 12 }}>
                {runner.logs.slice(-14).join("\n")}
              </pre>
            </div>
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
