import { useState } from "react";
import { Play, Terminal, Trash2 } from "lucide-react";
import { API_BASE } from "../api/client";

interface LogEntry {
  cmd: string;
  output: string;
  exitCode: number;
}

export function AgyTerminalView() {
  const [mode, setMode] = useState<"control-plane" | "local-bridge">("control-plane");
  const [bridgeUrl, setBridgeUrl] = useState("http://localhost:8787");
  const [command, setCommand] = useState("");
  const [running, setRunning] = useState(false);
  const [logs, setLogs] = useState<LogEntry[]>([
    {
      cmd: "info",
      output:
        "AGY Live Terminal connected to ENVIOR Control Plane (/api/v1/inbox/command).\nType structured commands ('harvest <topic>', 'investigate <topic>', 'scaffold <slug> <desc>', 'capabilities', 'status') OR plain English (e.g. 'go online on github and get a bunch of features').",
      exitCode: 0,
    },
  ]);

  async function runCmd(cmdToRun?: string) {
    const actual = (cmdToRun ?? command).trim();
    if (!actual) return;
    setRunning(true);
    setCommand("");
    try {
      const endpoint =
        mode === "control-plane"
          ? `${API_BASE}/api/v1/inbox/command`
          : `${bridgeUrl.replace(/\/$/, "")}/exec`;
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: actual }),
      });
      const data = await res.json();
      setLogs((prev) => [
        ...prev,
        {
          cmd: actual,
          output: (data.stdout || "") + (data.stderr ? `\n${data.stderr}` : "") || "(no output)",
          exitCode: data.exit_code ?? (res.ok ? 0 : res.status),
        },
      ]);
    } catch (err) {
      setLogs((prev) => [
        ...prev,
        {
          cmd: actual,
          output: `Command failed (${mode}): ${err instanceof Error ? err.message : String(err)}`,
          exitCode: -1,
        },
      ]);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card" style={{ padding: 18 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Terminal size={18} />
            <h2 style={{ margin: 0 }}>AGY Live Terminal</h2>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => void runCmd("go online on github and get a bunch of features")} disabled={running}>
              harvest github
            </button>
            <button type="button" className="btn btn-sm" onClick={() => void runCmd("investigate realtime workflow automation")} disabled={running}>
              investigate
            </button>
            <button type="button" className="btn btn-sm" onClick={() => void runCmd("self-build")} disabled={running}>
              self-build
            </button>
            <button type="button" className="btn btn-sm" onClick={() => void runCmd("discover")} disabled={running}>
              discover
            </button>
            <button type="button" className="btn btn-sm" onClick={() => void runCmd("capabilities")} disabled={running}>
              capabilities
            </button>
            <button type="button" className="btn btn-sm" onClick={() => void runCmd("status")} disabled={running}>
              status
            </button>
            <button type="button" className="btn btn-sm" onClick={() => void runCmd("health")} disabled={running}>
              health
            </button>
            <button type="button" className="btn btn-sm" onClick={() => void runCmd("help")} disabled={running}>
              help
            </button>
            <button type="button" className="btn btn-sm" onClick={() => setLogs([])}>
              <Trash2 size={14} style={{ marginRight: 4 }} /> Clear
            </button>
          </div>
        </div>
        <div style={{ marginTop: 10, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <span style={{ fontSize: 12, opacity: 0.7 }}>Target:</span>
          <button
            type="button"
            className={`btn btn-sm ${mode === "control-plane" ? "btn-primary" : ""}`}
            onClick={() => setMode("control-plane")}
          >
            Live Control Plane (Cloud/Local)
          </button>
          <button
            type="button"
            className={`btn btn-sm ${mode === "local-bridge" ? "btn-primary" : ""}`}
            onClick={() => setMode("local-bridge")}
          >
            Local Shell Bridge
          </button>
          {mode === "local-bridge" && (
            <input
              value={bridgeUrl}
              onChange={(e) => setBridgeUrl(e.target.value)}
              style={{ width: 220, padding: "4px 8px", fontSize: 12, borderRadius: 6, border: "1px solid var(--border)" }}
            />
          )}
        </div>
      </div>

      <div
        style={{
          background: "#11100f",
          color: "#f7f5f2",
          borderRadius: 12,
          padding: 16,
          minHeight: "52vh",
          maxHeight: "60vh",
          overflowY: "auto",
          fontFamily: "Consolas, 'Fira Code', monospace",
          fontSize: 13,
          border: "1px solid #2e2925",
        }}
      >
        {logs.map((entry, idx) => (
          <div key={idx} style={{ marginBottom: 14 }}>
            <div style={{ color: "#c6956e", fontWeight: 600 }}>
              envior@{mode}&gt; {entry.cmd}
            </div>
            <pre style={{ margin: "4px 0 0 0", whiteSpace: "pre-wrap", color: entry.exitCode === 0 ? "#e6e1db" : "#f87171" }}>
              {entry.output}
            </pre>
          </div>
        ))}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void runCmd();
        }}
        style={{ display: "flex", gap: 8 }}
      >
        <input
          value={command}
          onChange={(e) => setCommand(e.target.value)}
          placeholder="Type any command or plain English (e.g. 'go online on github and get a bunch of features', 'investigate rbac', 'capabilities')..."
          disabled={running}
          style={{
            flex: 1,
            padding: "10px 14px",
            borderRadius: 8,
            border: "1px solid var(--border)",
            fontFamily: "Consolas, monospace",
            fontSize: 13,
          }}
        />
        <button type="submit" className="btn btn-primary" disabled={running}>
          <Play size={14} style={{ marginRight: 6 }} /> {running ? "Running..." : "Run"}
        </button>
      </form>
    </div>
  );
}
