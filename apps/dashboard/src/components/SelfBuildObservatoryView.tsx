import { useEffect, useState } from "react";
import { BookOpen, CheckCircle2, FileText, Play, RefreshCw, Sparkles, Square } from "lucide-react";
import { API_BASE } from "../api/client";

interface StageInfo {
  id: number;
  agent: string;
  title: string;
  explanation: string;
  status: string;
  output: string;
  duration_s: number | null;
}

interface KnowledgeAddition {
  id: string;
  name: string;
  version: string;
  level: string;
  maturity: string;
  title: string;
  lesson: string;
  pr_file: string;
  roadmap_file: string;
  run_id: string;
  created_at: string;
}

interface SelfBuildStatus {
  running: boolean;
  auto_loop?: boolean;
  auto_loop_interval_seconds?: number;
  run_number?: number;
  run_id?: string;
  overall_status?: string;
  total_prs: number;
  completed_prs: string[];
  current_pr: string | null;
  latest_roadmap?: string | null;
  latest_pr?: string | null;
  catalog_capabilities?: number;
  catalog_verified_l3?: number;
  knowledge_added?: KnowledgeAddition[];
  stages?: StageInfo[];
  logs: string[];
}

interface InboxFile {
  name: string;
  size: number;
  content: string;
}

const API_INBOX = `${API_BASE}/api/v1/inbox`;

export function SelfBuildObservatoryView() {
  const [status, setStatus] = useState<SelfBuildStatus | null>(null);
  const [roadmaps, setRoadmaps] = useState<InboxFile[]>([]);
  const [prs, setPrs] = useState<InboxFile[]>([]);
  const [selectedDoc, setSelectedDoc] = useState<{ label: string; content: string } | null>(null);
  const [customGoal, setCustomGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");

  async function refreshAll() {
    try {
      const [stRes, listRes] = await Promise.all([
        fetch(`${API_INBOX}/status`),
        fetch(`${API_INBOX}/list`),
      ]);
      if (stRes.ok) {
        setStatus((await stRes.json()) as SelfBuildStatus);
      }
      if (listRes.ok) {
        const data = (await listRes.json()) as { roadmap?: InboxFile[]; prs?: InboxFile[] };
        setRoadmaps(data.roadmap ?? []);
        setPrs(data.prs ?? []);
      }
    } catch {
      // ignore transient network errors
    }
  }

  useEffect(() => {
    void refreshAll();
    const id = window.setInterval(() => void refreshAll(), 2000);
    return () => window.clearInterval(id);
  }, []);

  async function runSelfBuild() {
    setBusy(true);
    setNotice("Starting fresh DscvrySrch -> PR & Roadmap -> ENVIOR Self-Fix -> Knowledge Library cycle...");
    try {
      const res = await fetch(`${API_INBOX}/self-build`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal: customGoal.trim() || null, sync: false }),
      });
      if (res.ok) {
        setCustomGoal("");
        setNotice("Autonomous self-build cycle running — watch each stage update live below.");
        await refreshAll();
      } else {
        setNotice(`Could not start cycle (HTTP ${res.status}).`);
      }
    } finally {
      setBusy(false);
    }
  }

  async function toggleAutoLoop() {
    const nextEnabled = !status?.auto_loop;
    setBusy(true);
    try {
      const res = await fetch(`${API_INBOX}/auto-loop`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: nextEnabled, interval_seconds: 60 }),
      });
      if (res.ok) {
        setNotice(
          nextEnabled
            ? "Hands-free Auto-Loop ENABLED — ENVIOR will continuously generate fresh PRs/Roadmaps, self-heal, and grow the Knowledge Library every 60s."
            : "Continuous Auto-Loop paused."
        );
        await refreshAll();
      }
    } finally {
      setBusy(false);
    }
  }

  async function stopAll() {
    setBusy(true);
    try {
      await fetch(`${API_INBOX}/stop`, { method: "POST" });
      setNotice("Stopped active run and disabled auto-loop.");
      await refreshAll();
    } finally {
      setBusy(false);
    }
  }

  const stages = status?.stages ?? [];
  const knowledge = status?.knowledge_added ?? [];
  const isRunning = Boolean(status?.running);
  const autoLoopOn = Boolean(status?.auto_loop);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Hero Header & Controls */}
      <div className="card" style={{ padding: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: 12 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
              <Sparkles size={18} color="var(--accent)" />
              <h1 style={{ margin: 0, fontSize: 21 }}>Autonomous Self-Build &amp; Discovery Loop</h1>
            </div>
            <p style={{ margin: 0, color: "var(--text-secondary)", fontSize: 13 }}>
              Watch <strong>DscvrySrch</strong> and <strong>ENVIOR</strong> work on ENVIOR itself step-by-step: every run generates a fresh Roadmap &amp; PR, runs self-healing verification, and adds a new L3 capability to the Knowledge Library.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => void runSelfBuild()}
              disabled={busy || isRunning}
              style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              <Play size={14} /> {isRunning ? "Self-Build Running..." : "Run Fresh Self-Build Cycle"}
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => void toggleAutoLoop()}
              disabled={busy}
              style={{
                borderColor: autoLoopOn ? "var(--emerald)" : "var(--border)",
                color: autoLoopOn ? "var(--emerald)" : "var(--text)",
              }}
            >
              <RefreshCw size={14} /> {autoLoopOn ? "Auto-Loop: ON (60s)" : "Enable Hands-Free Auto-Loop"}
            </button>
            {(isRunning || autoLoopOn) && (
              <button type="button" className="btn" onClick={() => void stopAll()} disabled={busy}>
                <Square size={14} /> Stop
              </button>
            )}
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void runSelfBuild();
          }}
          style={{ display: "flex", gap: 8, marginTop: 14, flexWrap: "wrap" }}
        >
          <input
            value={customGoal}
            onChange={(e) => setCustomGoal(e.target.value)}
            placeholder="Optional custom goal for this cycle (leave blank to auto-pick next fresh ENVIOR improvement track)..."
            style={{ flex: 1, minWidth: 260, padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border)", fontSize: 13 }}
          />
          <button type="submit" className="btn" disabled={busy || isRunning}>
            Launch With Goal
          </button>
        </form>

        {notice && (
          <div style={{ marginTop: 10, fontSize: 12.5, color: "var(--accent)", fontWeight: 600 }}>
            {notice}
          </div>
        )}
      </div>

      {/* Live Metrics Strip */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 12 }}>
        <div className="card" style={{ padding: 14 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Completed Self-Build Runs</div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>{status?.run_number ?? 0}</div>
        </div>
        <div className="card" style={{ padding: 14 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Fresh Roadmaps &amp; PRs</div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>{roadmaps.length} / {prs.length}</div>
        </div>
        <div className="card" style={{ padding: 14 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Knowledge Library Total</div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4, color: "var(--emerald)" }}>
            {status?.catalog_capabilities ?? 0}
          </div>
        </div>
        <div className="card" style={{ padding: 14 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>L3 Verified Capabilities</div>
          <div style={{ fontSize: 24, fontWeight: 700, marginTop: 4 }}>{status?.catalog_verified_l3 ?? 0}</div>
        </div>
        <div className="card" style={{ padding: 14 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Loop Status</div>
          <div style={{ fontSize: 15, fontWeight: 700, marginTop: 8, textTransform: "uppercase", color: isRunning ? "var(--amber)" : "var(--emerald)" }}>
            {isRunning ? "Running" : status?.overall_status ?? "Ready"}
          </div>
        </div>
      </div>

      {/* Step-by-Step Live Stage Cards */}
      <div className="card" style={{ padding: 18 }}>
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Live Step-by-Step Execution</h2>
        {stages.length === 0 ? (
          <div style={{ fontSize: 13, color: "var(--text-secondary)" }}>
            Click <strong>Run Fresh Self-Build Cycle</strong> above to watch DscvrySrch and ENVIOR execute all 4 stages live.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {stages.map((st) => {
              const border =
                st.status === "running"
                  ? "var(--amber)"
                  : st.status === "passed"
                    ? "var(--emerald)"
                    : "var(--border)";
              return (
                <div
                  key={st.id}
                  style={{
                    border: `1px solid ${border}`,
                    borderRadius: 10,
                    padding: 14,
                    background: st.status === "running" ? "rgba(245, 158, 11, 0.06)" : "transparent",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                    <div>
                      <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "var(--amber)", letterSpacing: "0.06em" }}>
                        {st.agent}
                      </div>
                      <div style={{ fontSize: 15, fontWeight: 700, marginTop: 2 }}>{st.title}</div>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      {st.duration_s !== null && (
                        <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>{st.duration_s}s</span>
                      )}
                      <span
                        className="badge"
                        style={{
                          textTransform: "uppercase",
                          background:
                            st.status === "passed"
                              ? "rgba(16,185,129,0.18)"
                              : st.status === "running"
                                ? "rgba(245,158,11,0.18)"
                                : "rgba(148,163,184,0.15)",
                          color:
                            st.status === "passed"
                              ? "#34d399"
                              : st.status === "running"
                                ? "#fbbf24"
                                : "var(--text-secondary)",
                        }}
                      >
                        {st.status}
                      </span>
                    </div>
                  </div>
                  <p style={{ margin: "6px 0 8px", fontSize: 12.5, color: "var(--text-secondary)" }}>
                    {st.explanation}
                  </p>
                  {st.output && (
                    <pre
                      style={{
                        margin: 0,
                        padding: 10,
                        borderRadius: 8,
                        background: "#0d1117",
                        color: "#e6edf3",
                        fontSize: 12,
                        whiteSpace: "pre-wrap",
                        maxHeight: 160,
                        overflow: "auto",
                      }}
                    >
                      {st.output}
                    </pre>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Knowledge Library Additions + Fresh Roadmaps & PRs */}
      <div className="grid-2">
        <div className="card" style={{ padding: 18 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
            <BookOpen size={16} color="var(--emerald)" />
            <h3 style={{ margin: 0, fontSize: 15 }}>Recent Knowledge Library Additions</h3>
          </div>
          {knowledge.length === 0 ? (
            <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
              No autonomous additions recorded yet — run a cycle to publish a verified L3 capability.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 280, overflowY: "auto" }}>
              {[...knowledge].reverse().map((k) => (
                <div key={k.id} style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border)", fontSize: 12.5 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong>{k.name}</strong>
                    <span style={{ color: "#34d399", fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <CheckCircle2 size={12} /> {k.maturity} v{k.version}
                    </span>
                  </div>
                  <div style={{ color: "var(--text-secondary)", marginTop: 4 }}>{k.lesson}</div>
                  <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 4 }}>
                    PR: {k.pr_file} · Roadmap: {k.roadmap_file}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card" style={{ padding: 18 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
            <FileText size={16} color="var(--accent)" />
            <h3 style={{ margin: 0, fontSize: 15 }}>Generated Roadmaps &amp; PRs (Click to Inspect)</h3>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 280, overflowY: "auto" }}>
            {[...prs.slice(0, 8).map((f) => ({ kind: "PR", file: f })), ...roadmaps.slice(0, 8).map((f) => ({ kind: "Roadmap", file: f }))].map(
              ({ kind, file }) => (
                <button
                  key={`${kind}-${file.name}`}
                  type="button"
                  className="btn"
                  onClick={() => setSelectedDoc({ label: `${kind}: ${file.name}`, content: file.content })}
                  style={{ justifyContent: "space-between", textAlign: "left", fontSize: 12.5 }}
                >
                  <span>
                    <strong>[{kind}]</strong> {file.name}
                  </span>
                  <span style={{ opacity: 0.65 }}>{file.size} B</span>
                </button>
              )
            )}
          </div>
        </div>
      </div>

      {selectedDoc && (
        <div className="card" style={{ padding: 18 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <strong>{selectedDoc.label}</strong>
            <button type="button" className="btn btn-sm" onClick={() => setSelectedDoc(null)}>
              Close
            </button>
          </div>
          <pre
            style={{
              margin: 0,
              padding: 12,
              borderRadius: 8,
              background: "#0d1117",
              color: "#e6edf3",
              fontSize: 12.5,
              whiteSpace: "pre-wrap",
              maxHeight: 320,
              overflow: "auto",
            }}
          >
            {selectedDoc.content}
          </pre>
        </div>
      )}
    </div>
  );
}
