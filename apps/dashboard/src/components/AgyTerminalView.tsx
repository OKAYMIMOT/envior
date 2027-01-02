import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  ExternalLink,
  FileCode2,
  FileText,
  GitBranch,
  History,
  Monitor,
  Play,
  RefreshCw,
  Rocket,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Terminal,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import { API_BASE, getApiToken, type Project } from "../api/client";

type RunTarget = "local-bridge" | "control-plane";
type RunModeOption =
  | "auto"
  | "new_project"
  | "discovery_to_mvp"
  | "discovery_only"
  | "existing_project_test_repair"
  | "self_build";
type ArtifactTab = "stream" | "checks" | "roadmap" | "pr" | "preview";

interface BridgeHealth {
  status: string;
  ollama_reachable: boolean;
  ollama_models: string[];
  think_model?: string;
  code_model?: string;
  repos: Record<string, string>;
}

interface AcceptanceCheck {
  check_id: string;
  title: string;
  command: string;
  passed: boolean;
  before_passed: boolean | null;
  after_passed: boolean | null;
  output: string;
  duration_s: number;
}

interface StageEvent {
  seq: number;
  stage: string;
  status: string;
  message: string;
  elapsed_s: number;
  budget_s: number;
  created_at: string;
}

interface RepairEntry {
  attempt: number;
  source?: string;
  check_id?: string;
  status?: string;
  targeted_retest_passed?: boolean;
  regression_passed?: boolean;
  files_patched?: string[];
}

interface UnifiedRun {
  run_id: string;
  idempotency_key?: string;
  mode: string;
  prompt: string;
  repo_slug: string;
  project_slug: string;
  branch?: string;
  base_branch?: string;
  worktree_path?: string | null;
  status: string;
  current_stage?: string;
  completed_stages?: string[];
  stage_timings_s?: Record<string, number>;
  phase_budgets_min?: Record<string, number>;
  time_budget_minutes?: number;
  elapsed_s?: number;
  remaining_budget_s?: number;
  model_used?: string;
  ollama_reachable?: boolean;
  discovery_evidence?: {
    selected_workflow?: string;
    problem_statement?: string;
    evidence_refs?: string[];
    local_model_synthesis?: string;
    specialist_contributions?: Array<{ role: string; stance: string; summary: string }>;
  } | null;
  opportunities?: Array<{
    title: string;
    industry: string;
    pain_point: string;
    mvp_scope: string;
    evidence_note: string;
    launch_prompt: string;
  }>;
  roadmap_path?: string;
  roadmap_markdown?: string;
  draft_pr_path?: string;
  draft_pr_markdown?: string;
  acceptance_checks?: AcceptanceCheck[];
  changed_files?: string[];
  reused_capabilities?: string[];
  git_diff?: string;
  tests_passed?: boolean;
  rule001_passed?: boolean;
  repair_attempts?: number;
  repair_history?: RepairEntry[];
  failed_check?: AcceptanceCheck | null;
  preview_url?: string | null;
  local_preview_url?: string | null;
  resumable?: boolean;
  commit_sha?: string | null;
  production_deploy_approved?: boolean;
  production_deploy_actor?: string | null;
  error?: string | null;
  created_at?: string;
  updated_at?: string;
  events?: StageEvent[];
}

interface AgyTerminalViewProps {
  projects?: Project[];
  activeProjectSlug?: string;
  onOpenPreview?: (slug: string) => void;
  onRunComplete?: () => void;
  compact?: boolean;
}

const ACTIVE_RUN_STORAGE_KEY = "envior.terminal.activeRunId";
const ACTIVE_TARGET_STORAGE_KEY = "envior.terminal.target";

const STAGE_SEQUENCE = [
  "BOOTSTRAP",
  "DISCOVERY",
  "INTAKE",
  "BUILD_REPAIR",
  "VERIFY",
  "PREVIEW",
  "LEARN",
] as const;

const MODE_LABELS: Record<string, string> = {
  auto: "Auto-detect Mode",
  discovery_only: "DscvrySrch Only",
  discovery_to_mvp: "Discovery -> MVP",
  new_project: "New Project",
  existing_project_test_repair: "Test & Repair Repo",
  self_build: "Self-Build Worktree",
};

const PROMPT_PRESETS: Array<{
  id: string;
  label: string;
  mode: RunModeOption;
  repo: string;
  prompt: string;
}> = [
  {
    id: "discovery-only",
    label: "DscvrySrch (Find Next Workflow)",
    mode: "discovery_only",
    repo: "",
    prompt: "Run DscvrySrch to find the next overlooked workflow or industry to help.",
  },
  {
    id: "discovery-food",
    label: "Discovery -> 1h MVP (Food Logistics)",
    mode: "discovery_to_mvp",
    repo: "",
    prompt:
      "Find an overlooked workflow in food donation logistics. Build the strongest prototype you can verify in one hour. Use synthetic data. Begin.",
  },
  {
    id: "new-tool-lib",
    label: "New Project (Tool Library Check-In)",
    mode: "new_project",
    repo: "",
    prompt: "Build a check-in app for a community tool library. Begin.",
  },
  {
    id: "repair-harborlight",
    label: "Test & Repair Branch (Harborlight)",
    mode: "existing_project_test_repair",
    repo: "harborlight",
    prompt:
      "Test Harborlight's intake on mobile. Fix clear regressions in a branch and open a draft PR.",
  },
  {
    id: "self-build-restart",
    label: "Self-Build Worktree (Restart Recovery)",
    mode: "self_build",
    repo: "envior",
    prompt:
      "Improve Envior's restart recovery. Prove an interrupted job resumes without duplicating work.",
  },
];

function formatDuration(seconds?: number): string {
  const s = Math.max(0, Math.round(seconds ?? 0));
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return mins > 0 ? `${mins}m ${rem}s` : `${rem}s`;
}

function statusColor(status: string): string {
  if (status === "approved_merged" || status === "pushed" || status === "production_approved") {
    return "var(--emerald)";
  }
  if (status === "awaiting_decision") return "var(--sky)";
  if (status === "running") return "var(--amber)";
  if (status === "checkpointed" || status === "rejected_reverted" || status === "failed") {
    return "var(--rose)";
  }
  return "var(--text-secondary)";
}

export function AgyTerminalView({
  projects = [],
  activeProjectSlug = "",
  onOpenPreview,
  onRunComplete,
}: AgyTerminalViewProps) {
  const [target, setTarget] = useState<RunTarget>(() => {
    try {
      const saved = window.localStorage.getItem(ACTIVE_TARGET_STORAGE_KEY);
      return saved === "local-bridge" ? "local-bridge" : "control-plane";
    } catch {
      return "control-plane";
    }
  });
  const [bridgeUrl, setBridgeUrl] = useState("http://127.0.0.1:8787");
  const [bridgeHealth, setBridgeHealth] = useState<BridgeHealth | null>(null);
  const [mode, setMode] = useState<RunModeOption>("auto");
  const [selectedModel, setSelectedModel] = useState<string>("auto");
  const [selectedRepo, setSelectedRepo] = useState(activeProjectSlug);
  const [timeBudgetMin, setTimeBudgetMin] = useState(60);
  const [prompt, setPrompt] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [deciding, setDeciding] = useState(false);
  const [statusNotice, setStatusNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [runs, setRuns] = useState<UnifiedRun[]>([]);
  const [activeRun, setActiveRun] = useState<UnifiedRun | null>(null);
  const [liveTickOffset, setLiveTickOffset] = useState(0);
  const [artifactTab, setArtifactTab] = useState<ArtifactTab>("stream");
  const logEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (activeProjectSlug && !selectedRepo) {
      setSelectedRepo(activeProjectSlug);
    }
  }, [activeProjectSlug, selectedRepo]);

  const authHeaders = useCallback((): Record<string, string> => {
    const token = getApiToken();
    const h: Record<string, string> = { "Content-Type": "application/json" };
    if (token) h["Authorization"] = `Bearer ${token}`;
    return h;
  }, []);

  const cleanBridge = bridgeUrl.replace(/\/$/, "");

  const probeLocalBridge = useCallback(async () => {
    try {
      const res = await fetch(`${cleanBridge}/health`, { headers: authHeaders() });
      if (res.ok) {
        const data = (await res.json()) as BridgeHealth;
        setBridgeHealth(data);
        return data;
      }
      setBridgeHealth(null);
      return null;
    } catch {
      setBridgeHealth(null);
      return null;
    }
  }, [cleanBridge, authHeaders]);

  const fetchRunDetail = useCallback(
    async (runId: string, overrideTarget?: RunTarget): Promise<UnifiedRun | null> => {
      const eff = overrideTarget ?? target;
      const url =
        eff === "local-bridge"
          ? `${cleanBridge}/runs/${encodeURIComponent(runId)}`
          : `${API_BASE}/api/v1/inbox/terminal-runs/${encodeURIComponent(runId)}`;
      try {
        const res = await fetch(url, { headers: authHeaders() });
        if (!res.ok) return null;
        return (await res.json()) as UnifiedRun;
      } catch {
        return null;
      }
    },
    [target, cleanBridge, authHeaders]
  );

  const loadRuns = useCallback(
    async (overrideTarget?: RunTarget) => {
      const eff = overrideTarget ?? target;
      const url =
        eff === "local-bridge"
          ? `${cleanBridge}/runs?limit=30`
          : `${API_BASE}/api/v1/inbox/terminal-runs?limit=30`;
      try {
        const res = await fetch(url, { headers: authHeaders() });
        if (!res.ok) return;
        const data = (await res.json()) as { runs?: UnifiedRun[] };
        const list = Array.isArray(data.runs) ? data.runs : [];
        setRuns(list);
        if (!activeRun) {
          let preferredId = "";
          try {
            preferredId = window.localStorage.getItem(ACTIVE_RUN_STORAGE_KEY) || "";
          } catch {
            preferredId = "";
          }
          const match = list.find((r) => r.run_id === preferredId) ?? list[0] ?? null;
          if (match) {
            const full = await fetchRunDetail(match.run_id, eff);
            setActiveRun(full ?? match);
          }
        }
      } catch {
        // Ignore transient offline errors
      }
    },
    [target, cleanBridge, authHeaders, activeRun, fetchRunDetail]
  );

  // Probe local bridge on mount; auto-pair if local bridge is online and no target forced
  useEffect(() => {
    void (async () => {
      const health = await probeLocalBridge();
      if (health && !window.localStorage.getItem(ACTIVE_TARGET_STORAGE_KEY)) {
        setTarget("local-bridge");
        await loadRuns("local-bridge");
      } else {
        await loadRuns();
      }
    })();
  }, [probeLocalBridge]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    void loadRuns();
  }, [target]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live 1-second stopwatch while run is active
  useEffect(() => {
    setLiveTickOffset(0);
    if (!activeRun || activeRun.status !== "running") return;
    const t0 = Date.now();
    const tick = window.setInterval(() => {
      setLiveTickOffset(Math.floor((Date.now() - t0) / 1000));
    }, 1000);
    return () => window.clearInterval(tick);
  }, [activeRun?.run_id, activeRun?.status, activeRun?.elapsed_s]);

  // Live SSE streaming from /runs/{run_id}/stream (with automatic polling fallback)
  useEffect(() => {
    if (!activeRun || activeRun.status !== "running") return;
    let cancelled = false;
    const controller = new AbortController();
    const currentId = activeRun.run_id;
    const streamUrl =
      target === "local-bridge"
        ? `${cleanBridge}/runs/${encodeURIComponent(currentId)}/stream`
        : `${API_BASE}/api/v1/inbox/terminal-runs/${encodeURIComponent(currentId)}/stream`;

    void (async () => {
      try {
        const res = await fetch(streamUrl, {
          headers: authHeaders(),
          signal: controller.signal,
        });
        if (!res.ok || !res.body) return;
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (!cancelled) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split("\n\n");
          buffer = frames.pop() ?? "";
          for (const frame of frames) {
            let evType = "stage";
            let dataStr = "";
            for (const line of frame.split("\n")) {
              if (line.startsWith("event:")) evType = line.slice(6).trim();
              if (line.startsWith("data:")) dataStr += line.slice(5).trim();
            }
            if (!dataStr) continue;
            try {
              const parsed = JSON.parse(dataStr);
              if (evType === "snapshot" && parsed.run_id) {
                setActiveRun((prev) => ({
                  ...parsed,
                  events: prev?.events ?? [],
                }));
                void loadRuns();
                onRunComplete?.();
              } else if (evType === "stage" && typeof parsed.seq === "number") {
                setActiveRun((prev) => {
                  if (!prev || prev.run_id !== currentId) return prev;
                  const existing = prev.events ?? [];
                  if (existing.some((e) => e.seq === parsed.seq)) return prev;
                  return {
                    ...prev,
                    current_stage: parsed.stage || prev.current_stage,
                    elapsed_s: typeof parsed.elapsed_s === "number" ? parsed.elapsed_s : prev.elapsed_s,
                    events: [...existing, parsed as StageEvent],
                  };
                });
              }
            } catch {
              // ignore partial JSON frame
            }
          }
        }
      } catch {
        // Fallback polling below handles any SSE disconnect gracefully
      }
      if (!cancelled) {
        const fresh = await fetchRunDetail(currentId);
        if (fresh) {
          setActiveRun(fresh);
          if (fresh.status !== "running") {
            void loadRuns();
            onRunComplete?.();
          }
        }
      }
    })();

    const pollFallback = window.setInterval(() => {
      void (async () => {
        const fresh = await fetchRunDetail(currentId);
        if (!cancelled && fresh) {
          setActiveRun(fresh);
          if (fresh.status !== "running") {
            void loadRuns();
            onRunComplete?.();
          }
        }
      })();
    }, 2500);

    return () => {
      cancelled = true;
      controller.abort();
      window.clearInterval(pollFallback);
    };
  }, [activeRun?.run_id, activeRun?.status, target, cleanBridge, authHeaders, fetchRunDetail, loadRuns, onRunComplete]);

  useEffect(() => {
    if (artifactTab === "stream") {
      logEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [activeRun?.events?.length, artifactTab]);

  function selectTarget(next: RunTarget) {
    setTarget(next);
    setActiveRun(null);
    try {
      window.localStorage.setItem(ACTIVE_TARGET_STORAGE_KEY, next);
    } catch {
      // ignore storage failure
    }
  }

  async function launchRun(overridePrompt?: string, overrideMode?: RunModeOption, overrideRepo?: string) {
    const instruction = (overridePrompt ?? prompt).trim();
    if (!instruction) return;
    const effMode = overrideMode ?? mode;
    const effRepo = overrideRepo !== undefined ? overrideRepo : selectedRepo;
    setSubmitting(true);
    setErrorMsg(null);
    setStatusNotice(null);
    setArtifactTab("stream");

    try {
      const endpoint =
        target === "local-bridge"
          ? `${cleanBridge}/runs`
          : `${API_BASE}/api/v1/inbox/terminal-runs`;
      const res = await fetch(endpoint, {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({
          prompt: instruction,
          mode: effMode,
          model: selectedModel === "auto" ? null : selectedModel,
          repo_slug: effRepo || null,
          time_budget_minutes: timeBudgetMin,
          use_ollama: target === "local-bridge",
          sync: false,
        }),
      });
      if (!res.ok) {
        const detail = await res.text().catch(() => res.statusText);
        setErrorMsg(`Run launch failed (${res.status}): ${detail}`);
        return;
      }
      const created = (await res.json()) as UnifiedRun;
      setActiveRun(created);
      setPrompt("");
      try {
        window.localStorage.setItem(ACTIVE_RUN_STORAGE_KEY, created.run_id);
      } catch {
        // ignore storage error
      }
      setStatusNotice(
        `Started ${created.run_id} (${MODE_LABELS[created.mode] ?? created.mode}) — streaming progress live.`
      );
      void loadRuns();
    } catch (err) {
      setErrorMsg(
        target === "local-bridge"
          ? `Local AI Bridge unreachable at ${cleanBridge}. Start it with 'python scripts/envior_local_bridge.py' or switch to Control Plane.`
          : err instanceof Error
            ? err.message
            : "Failed to start run."
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function selectRun(runId: string) {
    const full = await fetchRunDetail(runId);
    if (full) {
      setActiveRun(full);
      try {
        window.localStorage.setItem(ACTIVE_RUN_STORAGE_KEY, full.run_id);
      } catch {
        // ignore
      }
    }
  }

  async function runLifecycleAction(action: "resume" | "approve" | "reject" | "approve-production") {
    if (!activeRun) return;
    setDeciding(true);
    setErrorMsg(null);
    setStatusNotice(null);
    try {
      const base =
        target === "local-bridge"
          ? `${cleanBridge}/runs/${encodeURIComponent(activeRun.run_id)}`
          : `${API_BASE}/api/v1/inbox/terminal-runs/${encodeURIComponent(activeRun.run_id)}`;
      const body =
        action === "approve"
          ? { push_remote: false }
          : action === "approve-production"
            ? { actor: "operator", notes: "Approved from Envior Terminal" }
            : action === "resume"
              ? { use_ollama: target === "local-bridge", sync: true }
              : {};
      const res = await fetch(`${base}/${action}`, {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const detail = await res.text().catch(() => res.statusText);
        setErrorMsg(`Action '${action}' failed (${res.status}): ${detail}`);
        return;
      }
      const fresh = await fetchRunDetail(activeRun.run_id);
      if (fresh) setActiveRun(fresh);
      void loadRuns();
      onRunComplete?.();
      if (action === "approve") {
        setStatusNotice(
          `Draft PR approved & merged for ${activeRun.run_id}. Production deployment remains a separate approval.`
        );
      } else if (action === "approve-production") {
        setStatusNotice(`Production deployment approved for ${activeRun.run_id}.`);
      } else if (action === "resume") {
        setStatusNotice(`Resumed ${activeRun.run_id} from checkpoint without duplicating completed stages.`);
      } else {
        setStatusNotice(`Rejected and cleanly reverted ${activeRun.run_id}.`);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : `Action '${action}' failed.`);
    } finally {
      setDeciding(false);
    }
  }

  const repoOptions = Array.from(
    new Set([
      ...Object.keys(bridgeHealth?.repos ?? {}),
      ...projects.map((p) => p.slug),
      "envior",
      "harborlight",
    ])
  ).filter(Boolean);

  const completedStages = new Set(activeRun?.completed_stages ?? []);
  const totalBudgetSec = (activeRun?.time_budget_minutes ?? timeBudgetMin) * 60;
  const elapsedSec = (activeRun?.elapsed_s ?? 0) + (activeRun?.status === "running" ? liveTickOffset : 0);
  const budgetPct = Math.min(100, Math.round((elapsedSec / Math.max(1, totalBudgetSec)) * 100));
  const resolvedPreviewHref = activeRun
    ? target === "local-bridge" && activeRun.local_preview_url
      ? `${cleanBridge}${activeRun.local_preview_url}`
      : activeRun.preview_url
        ? `${API_BASE}${activeRun.preview_url}`
        : null
    : null;

  return (
    <section
      aria-label="Envior Command Terminal"
      style={{ display: "flex", flexDirection: "column", gap: 14 }}
    >
      {/* Top Command Card */}
      <div className="card" style={{ padding: 18 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 10,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <div
              style={{
                width: 32,
                height: 32,
                borderRadius: 8,
                background: "var(--accent)",
                color: "#ffffff",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              <Terminal size={17} />
            </div>
            <div>
              <h2 style={{ margin: 0, fontSize: 17 }}>Envior Command Terminal</h2>
              <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                One instruction to working preview, ROADMAP.md, verified acceptance checks, and Draft PR.
              </div>
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "4px 10px",
                borderRadius: 999,
                fontSize: 11.5,
                fontWeight: 600,
                background: bridgeHealth?.ollama_reachable
                  ? "rgba(16, 185, 129, 0.14)"
                  : bridgeHealth
                    ? "rgba(217, 119, 6, 0.14)"
                    : "var(--bg-elevated)",
                color: bridgeHealth?.ollama_reachable
                  ? "var(--emerald)"
                  : bridgeHealth
                    ? "var(--amber)"
                    : "var(--text-secondary)",
                border: "1px solid var(--border-subtle)",
              }}
            >
              <Cpu size={12} />
              {bridgeHealth?.ollama_reachable
                ? `Local Model Online: ${bridgeHealth.think_model || bridgeHealth.ollama_models[0] || "ollama"}`
                : bridgeHealth
                  ? "Local Bridge Online (Ollama idle)"
                  : "Local Bridge Offline"}
            </span>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                void probeLocalBridge();
                void loadRuns();
              }}
              title="Refresh local bridge, models, and run history"
            >
              <RefreshCw size={12} /> Sync
            </button>
          </div>
        </div>

        {/* Execution Target, Mode, Project & Budget Controls */}
        <div
          style={{
            marginTop: 12,
            display: "flex",
            gap: 8,
            flexWrap: "wrap",
            alignItems: "center",
          }}
        >
          <button
            type="button"
            className={`btn btn-sm ${target === "local-bridge" ? "btn-primary" : ""}`}
            onClick={() => selectTarget("local-bridge")}
          >
            Local Bridge ({bridgeHealth ? "Online" : "8787"})
          </button>
          <button
            type="button"
            className={`btn btn-sm ${target === "control-plane" ? "btn-primary" : ""}`}
            onClick={() => selectTarget("control-plane")}
          >
            Control Plane
          </button>

          {target === "local-bridge" && (
            <input
              aria-label="Local bridge URL"
              className="input"
              value={bridgeUrl}
              onChange={(e) => setBridgeUrl(e.target.value)}
              style={{ width: 185, padding: "5px 8px", fontSize: 12 }}
            />
          )}

          <select
            aria-label="Execution mode"
            className="select"
            value={mode}
            onChange={(e) => setMode(e.target.value as RunModeOption)}
            style={{ fontSize: 12, padding: "5px 8px" }}
          >
            <option value="auto">Mode: Auto-detect</option>
            <option value="discovery_only">Mode: DscvrySrch Only</option>
            <option value="discovery_to_mvp">Mode: Discovery -&gt; 1h MVP</option>
            <option value="new_project">Mode: New Project</option>
            <option value="existing_project_test_repair">Mode: Test &amp; Repair Repo</option>
            <option value="self_build">Mode: Self-Build Worktree</option>
          </select>

          {target === "local-bridge" && (
            <select
              aria-label="Local Ollama model"
              className="select"
              value={selectedModel}
              onChange={(e) => setSelectedModel(e.target.value)}
              style={{ fontSize: 12, padding: "5px 8px" }}
            >
              <option value="auto">Model: Auto ({bridgeHealth?.think_model || "qwen3:8b"})</option>
              {(bridgeHealth?.ollama_models ?? []).map((m) => (
                <option key={m} value={m}>
                  Model: {m}
                </option>
              ))}
            </select>
          )}

          <select
            aria-label="Target project"
            className="select"
            value={selectedRepo}
            onChange={(e) => setSelectedRepo(e.target.value)}
            style={{ fontSize: 12, padding: "5px 8px" }}
          >
            <option value="">Project: Auto-scope</option>
            {repoOptions.map((slug) => (
              <option key={slug} value={slug}>
                Project: {slug}
              </option>
            ))}
          </select>

          <select
            aria-label="Measured time budget"
            className="select"
            value={timeBudgetMin}
            onChange={(e) => setTimeBudgetMin(Number(e.target.value))}
            style={{ fontSize: 12, padding: "5px 8px" }}
          >
            <option value={30}>Budget: 30m sprint</option>
            <option value={60}>Budget: 60m MVP target</option>
            <option value={90}>Budget: 90m deep run</option>
          </select>
        </div>

        {/* Flagship 4-Mode Prompt Presets */}
        <div style={{ marginTop: 10, display: "flex", gap: 6, flexWrap: "wrap" }}>
          {PROMPT_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              className="btn btn-sm"
              disabled={submitting}
              onClick={() => {
                setMode(preset.mode);
                setSelectedRepo(preset.repo);
                setPrompt(preset.prompt);
              }}
              style={{ fontSize: 11.5 }}
            >
              {preset.label}
            </button>
          ))}
        </div>

        {/* Single Prompt Input */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void launchRun();
          }}
          style={{ marginTop: 12, display: "flex", gap: 8 }}
        >
          <input
            aria-label="Instruction prompt"
            className="input"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled={submitting}
            placeholder="Type one instruction (e.g. 'Build a check-in app for a community tool library. Begin.')..."
            style={{
              flex: 1,
              fontFamily: '"JetBrains Mono", Consolas, monospace',
              fontSize: 13,
              padding: "10px 14px",
            }}
          />
          <button
            type="submit"
            className="btn btn-primary"
            disabled={submitting || !prompt.trim()}
            style={{ display: "inline-flex", alignItems: "center", gap: 6, fontWeight: 700 }}
          >
            <Play size={14} /> {submitting ? "Launching..." : "Start Run"}
          </button>
        </form>

        {statusNotice && (
          <div
            role="status"
            aria-live="polite"
            style={{
              marginTop: 10,
              fontSize: 12.5,
              color: "var(--emerald)",
              fontWeight: 600,
            }}
          >
            {statusNotice}
          </div>
        )}
        {errorMsg && (
          <div
            role="alert"
            style={{
              marginTop: 10,
              fontSize: 12.5,
              color: "var(--rose)",
              fontWeight: 600,
            }}
          >
            {errorMsg}
          </div>
        )}
      </div>

      {/* Main Split Workspace: Active Run + Persistent Run History */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr) 290px",
          gap: 14,
          alignItems: "start",
        }}
      >
        {/* Left: Active Run Monitor, Artifacts & Approvals */}
        <div className="card" style={{ padding: 18, display: "flex", flexDirection: "column", gap: 14 }}>
          {!activeRun ? (
            <div style={{ padding: "24px 8px", textAlign: "center", color: "var(--text-secondary)", fontSize: 13 }}>
              Pick a preset above or type an instruction to launch a persistent run with live streaming stages,
              ROADMAP.md, acceptance check evidence, and a Draft PR.
            </div>
          ) : (
            <>
              {/* Run Header + Clock */}
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "flex-start",
                  flexWrap: "wrap",
                  gap: 10,
                }}
              >
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <code style={{ fontSize: 13, fontWeight: 700, color: "var(--sky)" }}>
                      {activeRun.run_id}
                    </code>
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        padding: "2px 8px",
                        borderRadius: 999,
                        border: `1px solid ${statusColor(activeRun.status)}`,
                        color: statusColor(activeRun.status),
                      }}
                    >
                      {activeRun.status.toUpperCase()}
                    </span>
                    <span style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                      {MODE_LABELS[activeRun.mode] ?? activeRun.mode}
                    </span>
                    {activeRun.branch && (
                      <span
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 4,
                          fontSize: 11.5,
                          color: "var(--text-secondary)",
                        }}
                      >
                        <GitBranch size={12} /> <code>{activeRun.branch}</code>
                      </span>
                    )}
                  </div>
                  <div style={{ marginTop: 6, fontSize: 13, color: "var(--text-primary)" }}>
                    {activeRun.prompt}
                  </div>
                </div>

                {/* Visible 60-Minute Clock */}
                <div
                  style={{
                    background: "var(--bg-elevated)",
                    border: "1px solid var(--border-subtle)",
                    borderRadius: 10,
                    padding: "8px 12px",
                    minWidth: 195,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      fontSize: 11.5,
                      fontFamily: '"JetBrains Mono", Consolas, monospace',
                    }}
                  >
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <Clock size={12} color="var(--sky)" /> {formatDuration(elapsedSec)}
                    </span>
                    <span style={{ color: "var(--text-muted)" }}>
                      / {activeRun.time_budget_minutes ?? 60}m
                    </span>
                  </div>
                  <div
                    style={{
                      marginTop: 6,
                      height: 5,
                      borderRadius: 999,
                      background: "var(--border-subtle)",
                      overflow: "hidden",
                    }}
                  >
                    <div
                      style={{
                        width: `${budgetPct}%`,
                        height: "100%",
                        background: budgetPct > 85 ? "var(--amber)" : "var(--emerald)",
                      }}
                    />
                  </div>
                  <div style={{ marginTop: 4, fontSize: 10.5, color: "var(--text-muted)" }}>
                    Model: {activeRun.model_used || "deterministic"}
                  </div>
                </div>
              </div>

              {/* 7-Stage Pipeline Strip */}
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {STAGE_SEQUENCE.map((st) => {
                  const done = completedStages.has(st);
                  const current = activeRun.current_stage === st && activeRun.status === "running";
                  const sec = activeRun.stage_timings_s?.[st];
                  const budgetM = activeRun.phase_budgets_min?.[st];
                  return (
                    <div
                      key={st}
                      style={{
                        padding: "5px 9px",
                        borderRadius: 8,
                        fontSize: 11,
                        fontFamily: '"JetBrains Mono", Consolas, monospace',
                        background: done
                          ? "rgba(16, 185, 129, 0.14)"
                          : current
                            ? "rgba(6, 182, 212, 0.16)"
                            : "var(--bg-elevated)",
                        border: `1px solid ${done ? "rgba(16, 185, 129, 0.4)" : current ? "var(--sky)" : "var(--border-subtle)"}`,
                        color: done ? "var(--emerald)" : current ? "var(--sky)" : "var(--text-muted)",
                      }}
                    >
                      {done ? "✓ " : current ? "● " : ""}
                      {st}
                      {sec !== undefined ? ` (${sec.toFixed(1)}s)` : budgetM ? ` (${budgetM}m)` : ""}
                    </div>
                  );
                })}
              </div>

              {/* Checkpoint / Failed Check Callout */}
              {activeRun.status === "checkpointed" && (
                <div
                  role="alert"
                  style={{
                    padding: 12,
                    borderRadius: 10,
                    border: "1px solid var(--rose)",
                    background: "rgba(244, 63, 94, 0.08)",
                    fontSize: 12.5,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, color: "var(--rose)" }}>
                    <AlertTriangle size={15} />
                    Resumable Checkpoint Saved
                    {activeRun.failed_check ? ` — Failed Check: ${activeRun.failed_check.check_id}` : ""}
                  </div>
                  <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                    {activeRun.error ||
                      activeRun.failed_check?.output?.slice(0, 320) ||
                      "Run paused at checkpoint. Resume to continue without duplicating completed stages."}
                  </div>
                </div>
              )}

              {/* Action & Approval Bar */}
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                {resolvedPreviewHref && (
                  <>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => setArtifactTab("preview")}
                    >
                      <Monitor size={12} /> Show Live Preview
                    </button>
                    {onOpenPreview && target === "control-plane" && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => onOpenPreview(activeRun.project_slug)}
                      >
                        Open in Product Viewer
                      </button>
                    )}
                    <a
                      href={resolvedPreviewHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="btn btn-sm"
                      style={{ display: "inline-flex", alignItems: "center", gap: 5, textDecoration: "none" }}
                    >
                      <ExternalLink size={12} /> Open Preview Tab
                    </a>
                  </>
                )}

                {(activeRun.resumable || activeRun.status === "checkpointed") && (
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={deciding}
                    onClick={() => void runLifecycleAction("resume")}
                  >
                    <RotateCcw size={12} /> Resume Checkpoint
                  </button>
                )}

                {activeRun.status === "awaiting_decision" && activeRun.tests_passed && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={deciding}
                    onClick={() => void runLifecycleAction("approve")}
                    style={{
                      background: "var(--emerald)",
                      color: "#0b0c0e",
                      borderColor: "var(--emerald)",
                      fontWeight: 700,
                    }}
                  >
                    <ThumbsUp size={12} /> Approve Draft PR &amp; Merge
                  </button>
                )}

                {(activeRun.status === "awaiting_decision" || activeRun.status === "checkpointed") && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={deciding}
                    onClick={() => void runLifecycleAction("reject")}
                    style={{ borderColor: "var(--rose)", color: "var(--rose)" }}
                  >
                    <ThumbsDown size={12} /> Reject &amp; Revert
                  </button>
                )}

                {(activeRun.status === "approved_merged" || activeRun.status === "pushed") &&
                  !activeRun.production_deploy_approved && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={deciding}
                      onClick={() => void runLifecycleAction("approve-production")}
                      style={{
                        borderColor: "var(--amber)",
                        color: "var(--amber)",
                        fontWeight: 700,
                      }}
                    >
                      <Rocket size={12} /> Approve Production Deploy (Separate Gate)
                    </button>
                  )}

                {activeRun.production_deploy_approved && (
                  <span
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 5,
                      fontSize: 12,
                      color: "var(--emerald)",
                      fontWeight: 700,
                    }}
                  >
                    <ShieldCheck size={14} /> Production Deploy Approved
                  </span>
                )}
              </div>

              {/* Artifact Tabs */}
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", borderBottom: "1px solid var(--border-subtle)", paddingBottom: 10 }}>
                <button
                  type="button"
                  className={`btn btn-sm ${artifactTab === "stream" ? "btn-primary" : ""}`}
                  onClick={() => setArtifactTab("stream")}
                >
                  <Terminal size={12} /> Terminal Stream ({activeRun.events?.length ?? 0})
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${artifactTab === "checks" ? "btn-primary" : ""}`}
                  onClick={() => setArtifactTab("checks")}
                >
                  <CheckCircle2 size={12} /> Acceptance Checks ({activeRun.acceptance_checks?.length ?? 0})
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${artifactTab === "roadmap" ? "btn-primary" : ""}`}
                  onClick={() => setArtifactTab("roadmap")}
                >
                  <FileText size={12} /> ROADMAP.md
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${artifactTab === "pr" ? "btn-primary" : ""}`}
                  onClick={() => setArtifactTab("pr")}
                >
                  <FileCode2 size={12} /> Draft PR &amp; Diff
                </button>
                {resolvedPreviewHref && (
                  <button
                    type="button"
                    className={`btn btn-sm ${artifactTab === "preview" ? "btn-primary" : ""}`}
                    onClick={() => setArtifactTab("preview")}
                  >
                    <Monitor size={12} /> Live Preview
                  </button>
                )}
              </div>

              {/* Ranked DscvrySrch Opportunities with 1-Click 1h MVP Launch */}
              {(activeRun.opportunities ?? []).length > 0 && (
                <div
                  style={{
                    display: "grid",
                    gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
                    gap: 10,
                  }}
                >
                  {(activeRun.opportunities ?? []).map((opp, idx) => (
                    <div
                      key={idx}
                      style={{
                        padding: 12,
                        borderRadius: 10,
                        background: "var(--bg-elevated)",
                        border: "1px solid var(--border-subtle)",
                        display: "flex",
                        flexDirection: "column",
                        justifyContent: "space-between",
                        gap: 8,
                      }}
                    >
                      <div>
                        <div style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-primary)" }}>
                          <Sparkles size={12} color="var(--sky)" style={{ marginRight: 5 }} />
                          {opp.title}
                        </div>
                        <div style={{ marginTop: 4, fontSize: 11.5, color: "var(--text-secondary)" }}>
                          {opp.pain_point}
                        </div>
                        <div style={{ marginTop: 4, fontSize: 11, color: "var(--text-muted)" }}>
                          {opp.mvp_scope}
                        </div>
                      </div>
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        disabled={submitting}
                        onClick={() => {
                          setMode("discovery_to_mvp");
                          void launchRun(opp.launch_prompt, "discovery_to_mvp", "");
                        }}
                      >
                        <Play size={11} /> Build in 1 Hour
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {/* Tab Content */}
              {artifactTab === "stream" && (
                <div
                  role="log"
                  aria-live="polite"
                  style={{
                    background: "#0d0f12",
                    color: "#e6e9ef",
                    borderRadius: 10,
                    padding: 14,
                    minHeight: 240,
                    maxHeight: 360,
                    overflowY: "auto",
                    fontFamily: '"JetBrains Mono", Consolas, monospace',
                    fontSize: 12.5,
                    border: "1px solid var(--border-subtle)",
                  }}
                >
                  {(activeRun.events ?? []).length === 0 ? (
                    <div style={{ color: "var(--text-muted)" }}>Waiting for stage events...</div>
                  ) : (
                    (activeRun.events ?? []).map((ev) => (
                      <div key={ev.seq} style={{ marginBottom: 8, lineHeight: 1.45 }}>
                        <span style={{ color: "#6b7280" }}>[{formatDuration(ev.elapsed_s)}] </span>
                        <span style={{ color: "#06b6d4", fontWeight: 700 }}>{ev.stage}</span>
                        <span style={{ color: ev.status === "failed" || ev.status === "checkpointed" ? "#f43f5e" : "#10b981" }}>
                          {" "}
                          ({ev.status})
                        </span>
                        <span>: {ev.message}</span>
                      </div>
                    ))
                  )}
                  <div ref={logEndRef} />
                </div>
              )}

              {artifactTab === "checks" && (
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  {activeRun.discovery_evidence && (
                    <div
                      style={{
                        padding: 12,
                        borderRadius: 8,
                        background: "var(--bg-elevated)",
                        border: "1px solid var(--border-subtle)",
                        fontSize: 12.5,
                      }}
                    >
                      <strong>DscvrySrch Evidence:</strong> {activeRun.discovery_evidence.selected_workflow} (
                      {activeRun.discovery_evidence.evidence_refs?.length ?? 0} references)
                    </div>
                  )}
                  {(activeRun.acceptance_checks ?? []).length === 0 ? (
                    <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
                      No acceptance checks recorded yet.
                    </div>
                  ) : (
                    (activeRun.acceptance_checks ?? []).map((chk) => (
                      <div
                        key={chk.check_id}
                        style={{
                          padding: 12,
                          borderRadius: 8,
                          background: "var(--bg-elevated)",
                          border: `1px solid ${chk.passed ? "rgba(16, 185, 129, 0.35)" : "var(--rose)"}`,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                          <strong style={{ fontSize: 13 }}>
                            {chk.passed ? "✓" : "✗"} {chk.title} (<code>{chk.check_id}</code>)
                          </strong>
                          <span style={{ fontSize: 11.5, color: "var(--text-secondary)" }}>
                            {chk.before_passed !== null && (
                              <>Before: {chk.before_passed ? "PASS" : "FAIL"} -&gt; </>
                            )}
                            After: <strong style={{ color: chk.passed ? "var(--emerald)" : "var(--rose)" }}>{chk.passed ? "PASS" : "FAIL"}</strong> ({chk.duration_s.toFixed(2)}s)
                          </span>
                        </div>
                        <pre
                          style={{
                            margin: "8px 0 0",
                            padding: 8,
                            borderRadius: 6,
                            background: "#0d0f12",
                            color: "#d1d5db",
                            fontSize: 11.5,
                            overflowX: "auto",
                            maxHeight: 160,
                            whiteSpace: "pre-wrap",
                          }}
                        >
                          {chk.output || "(no output)"}
                        </pre>
                      </div>
                    ))
                  )}
                  {(activeRun.repair_history ?? []).length > 0 && (
                    <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      <strong>Self-Healing Repair Loop ({activeRun.repair_attempts} attempt(s)):</strong>
                      <ul style={{ margin: "6px 0 0 18px" }}>
                        {(activeRun.repair_history ?? []).map((rh, i) => (
                          <li key={i}>
                            Attempt {rh.attempt} [{rh.source}] on <code>{rh.check_id || "suite"}</code>: {rh.status}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {artifactTab === "roadmap" && (
                <pre
                  style={{
                    margin: 0,
                    padding: 14,
                    borderRadius: 10,
                    background: "#0d0f12",
                    color: "#e6e9ef",
                    fontSize: 12.5,
                    whiteSpace: "pre-wrap",
                    maxHeight: 360,
                    overflowY: "auto",
                    border: "1px solid var(--border-subtle)",
                  }}
                >
                  {activeRun.roadmap_markdown || "ROADMAP.md will appear as soon as the INTAKE stage finishes."}
                </pre>
              )}

              {artifactTab === "pr" && (
                <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                  <pre
                    style={{
                      margin: 0,
                      padding: 14,
                      borderRadius: 10,
                      background: "#0d0f12",
                      color: "#e6e9ef",
                      fontSize: 12,
                      whiteSpace: "pre-wrap",
                      maxHeight: 220,
                      overflowY: "auto",
                      border: "1px solid var(--border-subtle)",
                    }}
                  >
                    {activeRun.draft_pr_markdown || "Draft PR summary will be generated at PREVIEW stage."}
                  </pre>
                  {activeRun.git_diff && (
                    <pre
                      style={{
                        margin: 0,
                        padding: 14,
                        borderRadius: 10,
                        background: "#090b0e",
                        color: "#93c5fd",
                        fontSize: 11.5,
                        whiteSpace: "pre-wrap",
                        maxHeight: 220,
                        overflowY: "auto",
                        border: "1px solid var(--border-subtle)",
                      }}
                    >
                      {activeRun.git_diff}
                    </pre>
                  )}
                </div>
              )}

              {artifactTab === "preview" && resolvedPreviewHref && (
                <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    Live interactive preview: <code>{resolvedPreviewHref}</code>
                  </div>
                  <iframe
                    title={`Live preview for ${activeRun.project_slug}`}
                    src={resolvedPreviewHref}
                    style={{
                      width: "100%",
                      height: 460,
                      borderRadius: 10,
                      border: "1px solid var(--border-strong)",
                      background: "#0c1118",
                    }}
                  />
                </div>
              )}
            </>
          )}
        </div>

        {/* Right: Persistent Run History Across All 4 Modes */}
        <aside className="card" aria-label="Run History" style={{ padding: 14, display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, fontWeight: 700 }}>
              <History size={14} /> Run History ({runs.length})
            </span>
            <button type="button" className="btn btn-sm" onClick={() => void loadRuns()} title="Reload run history">
              <RefreshCw size={11} />
            </button>
          </div>
          {runs.length === 0 ? (
            <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "12px 4px" }}>
              No persisted runs yet on {target}.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 480, overflowY: "auto" }}>
              {runs.map((item) => {
                const selected = activeRun?.run_id === item.run_id;
                return (
                  <button
                    key={item.run_id}
                    type="button"
                    onClick={() => void selectRun(item.run_id)}
                    style={{
                      textAlign: "left",
                      padding: "9px 10px",
                      borderRadius: 8,
                      cursor: "pointer",
                      background: selected ? "rgba(49, 92, 75, 0.22)" : "var(--bg-elevated)",
                      border: `1px solid ${selected ? "var(--accent)" : "var(--border-subtle)"}`,
                      color: "var(--text-primary)",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                      <code style={{ fontSize: 11.5, color: "var(--sky)" }}>{item.run_id}</code>
                      <span style={{ fontSize: 10.5, fontWeight: 700, color: statusColor(item.status) }}>
                        {item.status}
                      </span>
                    </div>
                    <div
                      style={{
                        marginTop: 4,
                        fontSize: 11.5,
                        color: "var(--text-secondary)",
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                      }}
                    >
                      {item.prompt}
                    </div>
                    <div style={{ marginTop: 3, fontSize: 10.5, color: "var(--text-muted)" }}>
                      {item.repo_slug} · {formatDuration(item.elapsed_s)}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </aside>
      </div>
    </section>
  );
}
