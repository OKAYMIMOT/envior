import { useState } from "react";
import { Terminal, Play, Trash2 } from "lucide-react";

interface LogEntry {
  cmd: string;
  output: string;
  exitCode: number;
}

export function AgyTerminalView() {
  const [bridgeUrl, setBridgeUrl] = useState("http://localhost:8787");
  const [command, setCommand] = useState("");
  const [running, setRunning] = useState(false);
  const [logs, setLogs] = useState<LogEntry[]>([
    {
      cmd: "info",
      output:
        "AGY Embedded Terminal connected to local bridge (http://localhost:8787).\nType any agy CLI command (e.g. agy --help) or PowerShell command below.",
      exitCode: 0,
    },
  ]);

  async function runCmd(cmdToRun?: string) {
    const actual = (cmdToRun ?? command).trim();
    if (!actual) return;
    setRunning(true);
    setCommand("");
    try {
      const res = await fetch(`${bridgeUrl.replace(/\/$/, "")}/exec`, {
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
          output:
            `Could not reach local AGY bridge at ${bridgeUrl}.\n` +
            `Start it locally: python C:\\Users\\miles\\ENVIOR\\scripts\\agy_terminal_bridge.py\n` +
            `Error: ${err instanceof Error ? err.message : String(err)}`,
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
            <h2 style={{ margin: 0 }}>AGY Terminal</h2>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button className="btn-secondary" onClick={() => runCmd("agy --version")} disabled={running}>
              agy --version
            </button>
            <button className="btn-secondary" onClick={() => runCmd("git status -s")} disabled={running}>
              git status
            </button>
            <button className="btn-secondary" onClick={() => setLogs([])}>
              <Trash2 size={14} style={{ marginRight: 4 }} /> Clear
            </button>
          </div>
        </div>
        <div style={{ marginTop: 10, display: "flex", gap: 8, alignItems: "center" }}>
          <span style={{ fontSize: 12, opacity: 0.7 }}>Local Bridge:</span>
          <input
            value={bridgeUrl}
            onChange={(e) => setBridgeUrl(e.target.value)}
            style={{ width: 240, padding: "4px 8px", fontSize: 12, borderRadius: 6, border: "1px solid var(--border)" }}
          />
        </div>
      </div>

      <div
        style={{
          background: "#11100f",
          color: "#f7f5f2",
          borderRadius: 12,
          padding: 16,
          minHeight: "55vh",
          maxHeight: "62vh",
          overflowY: "auto",
          fontFamily: "Consolas, 'Fira Code', monospace",
          fontSize: 13,
          border: "1px solid #2e2925",
        }}
      >
        {logs.map((entry, idx) => (
          <div key={idx} style={{ marginBottom: 14 }}>
            <div style={{ color: "#c6956e", fontWeight: 600 }}>
              PS C:\Users\miles\ENVIOR&gt; {entry.cmd}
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
          placeholder="Type an agy or PowerShell command and press Enter..."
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
        <button type="submit" className="btn-primary" disabled={running}>
          <Play size={14} style={{ marginRight: 6 }} /> {running ? "Running..." : "Run"}
        </button>
      </form>
    </div>
  );
}
