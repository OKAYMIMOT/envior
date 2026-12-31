import { useEffect, useState } from "react";
import {
  BookOpen,
  CheckCircle2,
  Cpu,
  FileText,
  GitBranch,
  Play,
  RefreshCw,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { API_BASE, getApiToken } from "../api/client";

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

interface HarvestedFeature {
  repo_full_name: string;
  html_url: string;
  stars: number;
  license_spdx: string;
  language: string;
  description: string;
  topics: string[];
  extracted_features: string[];
  capability_name: string;
  capability_level: string;
}

interface BlockedRepo {
  repo_full_name: string;
  html_url: string;
  license_spdx: string;
  reason: string;
}

interface SelfBuildStatus {
  running: boolean;
  auto_loop?: boolean;
  auto_loop_interval_seconds?: number;
  run_number?: number;
  run_id?: string;
  intent?: string;
  user_prompt?: string;
  overall_status?: string;
  total_prs: number;
  completed_prs: string[];
  current_pr: string | null;
  latest_roadmap?: string | null;
  latest_pr?: string | null;
  catalog_capabilities?: number;
  catalog_verified_l3?: number;
  knowledge_added?: KnowledgeAddition[];
  harvested_features?: HarvestedFeature[];
  blocked_repos?: BlockedRepo[];
  errors?: string[];
  stages?: StageInfo[];
  logs: string[];
}

interface InboxFile {
  name: string;
  size: number;
  content: string;
}

interface LocalEditRun {
  run_id: string;
  action_type?: string;
  repo_slug: string;
  branch: string;
  prompt: string;
  think_notes: string;
  changed_files: string[];
  git_diff: string;
  tests_passed: boolean;
  test_output: string;
  harvested_features?: HarvestedFeature[];
  blocked_repos?: BlockedRepo[];
  error?: string;
  status: string;
}

interface BridgeHealth {
  status: string;
  ollama_reachable: boolean;
  ollama_models: string[];
  think_model?: string;
  code_model?: string;
  repos: Record<string, string>;
}

const API_INBOX = `${API_BASE}/api/v1/inbox`;
const LOCAL_BRIDGE = "http://127.0.0.1:8787";

export function SelfBuildObservatoryView() {
  const [status, setStatus] = useState<SelfBuildStatus | null>(null);
  const [roadmaps, setRoadmaps] = useState<InboxFile[]>([]);
  const [prs, setPrs] = useState<InboxFile[]>([]);
  const [selectedDoc, setSelectedDoc] = useState<{ label: string; content: string } | null>(null);
  const [customGoal, setCustomGoal] = useState("");
  const [targetRepo, setTargetRepo] = useState("envior");
  const [busy, setBusy] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [notice, setNotice] = useState("");
  const [noticeError, setNoticeError] = useState(false);

  // Local AI Bridge ($0 Ollama) state
  const [bridge, setBridge] = useState<BridgeHealth | null>(null);
  const [localRun, setLocalRun] = useState<LocalEditRun | null>(null);
  const [harvestedFeatures, setHarvestedFeatures] = useState<HarvestedFeature[]>([]);
  const [blockedRepos, setBlockedRepos] = useState<BlockedRepo[]>([]);
  const [deciding, setDeciding] = useState(false);

  useEffect(() => {
    if (!busy) {
      setElapsedSec(0);
      return;
    }
    const t0 = Date.now();
    const timer = window.setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - t0) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [busy]);

  function bridgeHeaders(): Record<string, string> {
    const token = getApiToken();
    const h: Record<string, string> = { "Content-Type": "application/json" };
    if (token) h["Authorization"] = `Bearer ${token}`;
    return h;
  }

  async function probeBridge() {
    try {
      const res = await fetch(`${LOCAL_BRIDGE}/health`, { headers: bridgeHeaders() });
      if (res.ok) {
        setBridge((await res.json()) as BridgeHealth);
      } else {
        setBridge(null);
      }
    } catch {
      setBridge(null);
    }
  }

  async function refreshAll() {
    try {
      const [stRes, listRes] = await Promise.all([
        fetch(`${API_INBOX}/status`),
        fetch(`${API_INBOX}/list`),
      ]);
      if (stRes.ok) {
        const stData = (await stRes.json()) as SelfBuildStatus;
        setStatus(stData);
        if (stData.harvested_features && stData.harvested_features.length > 0) {
          setHarvestedFeatures(stData.harvested_features);
          setBlockedRepos(stData.blocked_repos ?? []);
        }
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
    void probeBridge();
    const id = window.setInterval(() => void refreshAll(), 2500);
    return () => window.clearInterval(id);
  }, []);

  function isGitHubHarvestPrompt(text: string): boolean {
    const p = text.toLowerCase();
    return (
      (p.includes("github") || p.includes("online") || p.includes("harvest") || p.includes("open source")) &&
      (p.includes("feature") || p.includes("repo") || p.includes("get ") || p.includes("find") || p.includes("search") || p.includes("fetch") || p.includes("harvest"))
    );
  }

  async function runGitHubHarvest(overridePrompt?: string) {
    const goalText = (overridePrompt ?? customGoal).trim() || "go online on github and get a bunch of features";
    setBusy(true);
    setNoticeError(false);
    setLocalRun(null);
    setNotice(`Searching GitHub online for permissive features: "${goalText}"...`);
    try {
      const res = await fetch(`${API_INBOX}/harvest-github`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: goalText, max_repos: 8, enable_live_network: true }),
      });
      if (!res.ok) {
        const detail = await res.text().catch(() => res.statusText);
        setNoticeError(true);
        setNotice(`GitHub harvest failed (${res.status}): ${detail}`);
        return;
      }
      const data = (await res.json()) as {
        harvested_features?: HarvestedFeature[];
        blocked_repos?: BlockedRepo[];
        errors?: string[];
        catalog_capabilities?: number;
      };
      const feats = data.harvested_features ?? [];
      const blocked = data.blocked_repos ?? [];
      setHarvestedFeatures(feats);
      setBlockedRepos(blocked);
      if (feats.length > 0) {
        setNotice(
          `Harvested ${feats.length} real permissive GitHub repo(s) into Knowledge Library (total: ${data.catalog_capabilities ?? "?"}; blocked ${blocked.length} non-permissive).`
        );
        setCustomGoal("");
      } else {
        setNoticeError(true);
        setNotice(
          `No permissive GitHub repos admitted${data.errors?.length ? `: ${data.errors.join("; ")}` : "."}`
        );
      }
      await refreshAll();
    } catch (err) {
      setNoticeError(true);
      setNotice(`GitHub harvest error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function runSelfBuild() {
    const typed = customGoal.trim();
    if (typed && isGitHubHarvestPrompt(typed)) {
      await runGitHubHarvest(typed);
      return;
    }

    setBusy(true);
    setNoticeError(false);
    setLocalRun(null);
    const goalText =
      typed ||
      `Analyze ${targetRepo}, think through the highest-leverage refinement, edit cleanly, verify with tests, and grow the Knowledge Library.`;
    setNotice(
      bridge?.ollama_reachable
        ? `Running $0 Local AI (${bridge.think_model ?? "qwen3:8b"} + ${bridge.code_model ?? "qwen2.5-coder:14b"}) on '${targetRepo}' for: "${goalText.slice(0, 90)}"...`
        : `Executing control-plane cycle for: "${goalText.slice(0, 90)}"...`
    );
    try {
      // 1. Run Control-Plane cycle with the user's actual goal
      const res = await fetch(`${API_INBOX}/self-build`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ goal: goalText, sync: false }),
      });

      // 2. If Local AI Bridge is online, execute real Ollama Think -> Branch -> Edit -> Pytest -> Diff!
      if (bridge) {
        const bRes = await fetch(`${LOCAL_BRIDGE}/ai/think-and-edit`, {
          method: "POST",
          headers: bridgeHeaders(),
          body: JSON.stringify({
            repo_slug: targetRepo,
            prompt: goalText,
            auto_push: false,
            use_ollama: bridge.ollama_reachable,
          }),
        });
        if (!bRes.ok) {
          const detail = await bRes.text().catch(() => bRes.statusText);
          setNoticeError(true);
          setNotice(`Local AI Bridge returned ${bRes.status}: ${detail}`);
        } else {
          const runData = (await bRes.json()) as LocalEditRun;
          setLocalRun(runData);
          if (runData.action_type === "github_harvest" && runData.harvested_features) {
            setHarvestedFeatures(runData.harvested_features);
            setBlockedRepos(runData.blocked_repos ?? []);
            setNotice(runData.think_notes);
            setCustomGoal("");
          } else if (runData.status === "failed_no_edits") {
            setNoticeError(true);
            setNotice(runData.error || "Local AI did not produce valid code edits. See details below.");
          } else {
            setNotice(
              runData.tests_passed
                ? `Local AI edited ${runData.changed_files.length} file(s) on branch ${runData.branch} (Tests PASSED). Review diff to Approve & Push or Reject & Revert.`
                : `Local AI edited ${runData.changed_files.length} file(s) on branch ${runData.branch} with test failures — review diff or Reject & Revert.`
            );
            setCustomGoal("");
          }
        }
      } else if (res.ok) {
        setNotice("Autonomous cycle running on Control Plane — watch stages update live below.");
        setCustomGoal("");
      } else {
        setNoticeError(true);
        setNotice(`Control Plane returned HTTP ${res.status}.`);
      }

      await refreshAll();
    } catch (err) {
      setNoticeError(true);
      setNotice(`Run error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function decideLocalRun(decision: "approve" | "reject", pushRemote = true) {
    if (!localRun) return;
    setDeciding(true);
    try {
      const endpoint = decision === "approve" ? "/git/approve-push" : "/git/reject-revert";
      const res = await fetch(`${LOCAL_BRIDGE}${endpoint}`, {
        method: "POST",
        headers: bridgeHeaders(),
        body: JSON.stringify({
          run_id: localRun.run_id,
          push_remote: pushRemote,
          commit_message: `feat(${localRun.repo_slug}): ${localRun.prompt.slice(0, 72)}`,
        }),
      });
      const data = await res.json();
      await fetch(`${API_INBOX}/runs/${encodeURIComponent(localRun.run_id)}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision, notes: JSON.stringify(data) }),
      });
      setLocalRun((prev) => (prev ? { ...prev, status: data.status || decision } : null));
      setNotice(
        decision === "approve"
          ? `Approved & merged (${data.commit_sha ?? "ok"})${data.pushed ? " + pushed to origin!" : " locally."}`
          : `Rejected & cleanly reverted branch ${localRun.branch}.`
      );
      await refreshAll();
    } catch (err) {
      setNotice(`Decision error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setDeciding(false);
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
  const repoOptions = bridge ? Object.keys(bridge.repos) : ["envior", "harborlight", "filmbrain", "movingon"];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Hero Header & Controls */}
      <div className="card" style={{ padding: 20 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", flexWrap: "wrap", gap: 12 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4, flexWrap: "wrap" }}>
              <Sparkles size={18} color="var(--accent)" />
              <h1 style={{ margin: 0, fontSize: 21 }}>Autonomous Self-Build &amp; Local AI Loop</h1>
              <span
                className="badge"
                style={{
                  background: bridge?.ollama_reachable ? "rgba(16,185,129,0.18)" : "rgba(245,158,11,0.18)",
                  color: bridge?.ollama_reachable ? "#34d399" : "#fbbf24",
                }}
              >
                <Cpu size={11} style={{ marginRight: 4 }} />
                {bridge?.ollama_reachable
                  ? `$0 Local AI Online (${bridge.think_model} + ${bridge.code_model})`
                  : bridge
                    ? "Local Bridge Online (Start Ollama)"
                    : "Cloud Mode (Start Local Bridge for Git/Ollama Edits)"}
              </span>
            </div>
            <p style={{ margin: 0, color: "var(--text-secondary)", fontSize: 13 }}>
              Every run thinks &amp; refines, generates a <strong>fresh numbered Roadmap &amp; PR</strong>, edits &amp; tests code on an isolated branch with <strong>Approve &amp; Push / Reject &amp; Revert</strong>, and adds <strong>+1 L3 Capability</strong> to the Knowledge Library.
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
              <Play size={14} /> {busy || isRunning ? "Building..." : "Run Fresh Self-Build Cycle"}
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
              <RefreshCw size={14} /> {autoLoopOn ? "Auto-Loop: ON (60s)" : "Hands-Free Auto-Loop"}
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
          <select
            className="select"
            value={targetRepo}
            onChange={(e) => setTargetRepo(e.target.value)}
            style={{ width: 170 }}
          >
            {repoOptions.map((r) => (
              <option key={r} value={r}>
                Target: {r}
              </option>
            ))}
          </select>
          <input
            value={customGoal}
            onChange={(e) => setCustomGoal(e.target.value)}
            placeholder="Command ENVIOR (e.g. 'go online on github and get a bunch of features' or 'add a /ping route to app/main.py')..."
            style={{ flex: 1, minWidth: 260, padding: "8px 12px", borderRadius: 8, border: "1px solid var(--border)", fontSize: 13 }}
          />
          <button type="submit" className="btn btn-primary" disabled={busy || isRunning}>
            {busy ? `Working... (${elapsedSec}s)` : "Run Command"}
          </button>
          <button
            type="button"
            className="btn"
            disabled={busy || isRunning}
            onClick={() => void runGitHubHarvest()}
          >
            Harvest GitHub Online
          </button>
        </form>

        {notice && (
          <div
            style={{
              marginTop: 10,
              fontSize: 12.5,
              color: noticeError ? "#f87171" : "var(--accent)",
              fontWeight: 600,
            }}
          >
            {notice}
          </div>
        )}
      </div>

      {/* Live Harvested GitHub Features & Clean-License Gate Results */}
      {harvestedFeatures.length > 0 && (
        <div className="card" style={{ padding: 18, borderColor: "var(--emerald)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, marginBottom: 12 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Sparkles size={16} color="var(--emerald)" />
              <strong>Live Harvested GitHub Features ({harvestedFeatures.length} Permissive Repos Added)</strong>
            </div>
            {blockedRepos.length > 0 && (
              <span className="badge" style={{ background: "rgba(248,113,113,0.16)", color: "#f87171" }}>
                {blockedRepos.length} Non-Permissive / Copyleft Blocked
              </span>
            )}
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))", gap: 10 }}>
            {harvestedFeatures.map((feat) => (
              <div key={feat.repo_full_name} style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", fontSize: 12.5 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                  <a
                    href={feat.html_url}
                    target="_blank"
                    rel="noreferrer"
                    style={{ fontWeight: 700, color: "var(--accent)", textDecoration: "none" }}
                  >
                    {feat.repo_full_name}
                  </a>
                  <span className="badge" style={{ background: "rgba(16,185,129,0.18)", color: "#34d399" }}>
                    {feat.license_spdx} · ★{feat.stars.toLocaleString()}
                  </span>
                </div>
                <div style={{ color: "var(--text-secondary)", marginTop: 6 }}>
                  {feat.description || "Permissive OSS repository"}
                </div>
                {feat.topics.length > 0 && (
                  <div style={{ marginTop: 6, fontSize: 11, opacity: 0.75 }}>
                    Stack: {feat.language} · Topics: {feat.topics.slice(0, 5).join(", ")}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Live Local AI Diff + Approve & Push / Reject & Revert Gate */}
      {localRun && (
        <div className="card" style={{ padding: 18, borderColor: localRun.tests_passed ? "var(--emerald)" : "var(--amber)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, marginBottom: 12 }}>
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <GitBranch size={16} color="var(--emerald)" />
                <strong>
                  Local AI Branch: <code>{localRun.branch}</code> ({localRun.repo_slug})
                </strong>
                <span className="badge" style={{ background: localRun.tests_passed ? "rgba(16,185,129,0.2)" : "rgba(248,113,113,0.2)", color: localRun.tests_passed ? "#34d399" : "#f87171" }}>
                  {localRun.tests_passed ? "TESTS PASSED" : "TESTS FAILED"}
                </span>
                <span className="badge">{localRun.status}</span>
              </div>
              <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: 4 }}>
                Edited files: {localRun.changed_files.join(", ")}
              </div>
            </div>
            {localRun.status === "awaiting_decision" && (
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={deciding || !localRun.tests_passed}
                  onClick={() => void decideLocalRun("approve", true)}
                  style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
                >
                  <ThumbsUp size={13} /> Approve, Merge &amp; Push
                </button>
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={deciding}
                  onClick={() => void decideLocalRun("reject", false)}
                  style={{ color: "#f87171", borderColor: "rgba(248,113,113,0.4)", display: "inline-flex", alignItems: "center", gap: 6 }}
                >
                  <ThumbsDown size={13} /> Reject &amp; Revert
                </button>
              </div>
            )}
          </div>

          <div className="grid-2" style={{ gap: 12 }}>
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Architect Thinking ({bridge?.think_model ?? "qwen3:8b"})</div>
              <pre style={{ margin: 0, padding: 10, borderRadius: 8, background: "#0d1117", color: "#e6edf3", fontSize: 12, whiteSpace: "pre-wrap", maxHeight: 180, overflow: "auto" }}>
                {localRun.think_notes}
              </pre>
            </div>
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Real Verification Output (Ruff + Pytest)</div>
              <pre style={{ margin: 0, padding: 10, borderRadius: 8, background: "#0d1117", color: "#e6edf3", fontSize: 12, whiteSpace: "pre-wrap", maxHeight: 180, overflow: "auto" }}>
                {localRun.test_output}
              </pre>
            </div>
          </div>

          <div style={{ marginTop: 12 }}>
            <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Live Git Diff</div>
            <pre style={{ margin: 0, padding: 12, borderRadius: 8, background: "#0d1117", color: "#93c5fd", fontSize: 12, whiteSpace: "pre-wrap", maxHeight: 260, overflow: "auto" }}>
              {localRun.git_diff}
            </pre>
          </div>
        </div>
      )}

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
            {stages.map((st) => (
              <div
                key={st.id}
                style={{
                  border: `1px solid ${st.status === "running" ? "var(--amber)" : st.status === "passed" ? "var(--emerald)" : "var(--border)"}`,
                  borderRadius: 10,
                  padding: 14,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <div>
                    <div style={{ fontSize: 11, fontWeight: 700, textTransform: "uppercase", color: "var(--amber)" }}>
                      {st.agent}
                    </div>
                    <div style={{ fontSize: 15, fontWeight: 700, marginTop: 2 }}>{st.title}</div>
                  </div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    {st.duration_s !== null && <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>{st.duration_s}s</span>}
                    <span className="badge" style={{ textTransform: "uppercase" }}>{st.status}</span>
                  </div>
                </div>
                <p style={{ margin: "6px 0 8px", fontSize: 12.5, color: "var(--text-secondary)" }}>{st.explanation}</p>
                {st.output && (
                  <pre style={{ margin: 0, padding: 10, borderRadius: 8, background: "#0d1117", color: "#e6edf3", fontSize: 12, whiteSpace: "pre-wrap", maxHeight: 150, overflow: "auto" }}>
                    {st.output}
                  </pre>
                )}
              </div>
            ))}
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
              Run a cycle to publish a verified L3 capability.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 260, overflowY: "auto" }}>
              {[...knowledge].reverse().map((k) => (
                <div key={k.id} style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border)", fontSize: 12.5 }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <strong>{k.name}</strong>
                    <span style={{ color: "#34d399", fontWeight: 700, display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <CheckCircle2 size={12} /> {k.maturity} v{k.version}
                    </span>
                  </div>
                  <div style={{ color: "var(--text-secondary)", marginTop: 4 }}>{k.lesson}</div>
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
          <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 260, overflowY: "auto" }}>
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
          <pre style={{ margin: 0, padding: 12, borderRadius: 8, background: "#0d1117", color: "#e6edf3", fontSize: 12.5, whiteSpace: "pre-wrap", maxHeight: 320, overflow: "auto" }}>
            {selectedDoc.content}
          </pre>
        </div>
      )}
    </div>
  );
}
