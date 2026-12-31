import { useEffect, useRef, useState } from "react";
import {
  Activity,
  Bot,
  Box,
  CheckCircle2,
  FileText,
  FlaskConical,
  FolderKanban,
  LayoutDashboard,
  Moon,
  PanelBottom,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRight,
  Play,
  Plus,
  RefreshCw,
  Search,
  Server,
  Settings,
  Shield,
  Sun,
  Zap,
} from "lucide-react";
import {
  API_BASE,
  createEnvironment,
  createProject,
  deleteProject,
  ensureFreshApiSession,
  exchangeApiTokenForSession,
  fetchAuditEvents,
  fetchEnvironments,
  fetchProjects,
  fetchReports,
  fetchSecurityFindings,
  fetchSimulations,
  fetchTemplates,
  fetchTestRuns,
  provisionEnvironmentAll,
  runEnvironmentLifecycle,
  switchExperienceMode,
  transitionEnvironmentState,
  updateWorkspaceShellState,
  type AuditEvent,
  type AuthStatus,
  type Environment,
  type ExperienceMode,
  type Project,
  type ProjectTemplate,
  type SecurityFinding,
  type ShellActivityTab,
  type SimulationRun,
  type TestRun,
  type ValidationReport,
} from "./api/client";
import { Cpu, Globe, Inbox, Library, Monitor } from "lucide-react";
import { AgentObservatoryView } from "./components/AgentObservatoryView";
import { AgyTerminalView } from "./components/AgyTerminalView";
import { AiSafetyReliabilityView } from "./components/AiSafetyReliabilityView";
import { AssemblyFloorView } from "./components/AssemblyFloorView";
import { AssistantDrawer } from "./components/AssistantDrawer";
import { BentoOverview } from "./components/BentoOverview";
import { BlueprintView } from "./components/BlueprintView";
import { CommandPalette, type PaletteItem } from "./components/CommandPalette";
import { DatabaseChangesView } from "./components/DatabaseChangesView";
import { DonationInventoryRulesView } from "./components/DonationInventoryRulesView";
import { EvidenceOverOptimismView } from "./components/EvidenceOverOptimismView";
import { EvolutionTimelineView } from "./components/EvolutionTimelineView";
import { HomePortfolioPanel, type ProjectWorkspaceTab } from "./components/HomePortfolioWorkspace";
import { IntegrationDesignView } from "./components/IntegrationDesignView";
import { IntelligenceCommandCenterView } from "./components/IntelligenceCommandCenterView";
import { IntelligenceLibraryView } from "./components/IntelligenceLibraryView";
import { ModelObservatoryView } from "./components/ModelObservatoryView";
import { ModularMonolithView } from "./components/ModularMonolithView";
import { MovingOnLifecycleView } from "./components/MovingOnLifecycleView";
import { PlatformArchitectureView } from "./components/PlatformArchitectureView";
import { PreserveBeforeReplacingView } from "./components/PreserveBeforeReplacingView";
import { PreviewsView } from "./components/PreviewsView";
import { ProductionCertificationView } from "./components/ProductionCertificationView";
import { ProductViewerView } from "./components/ProductViewerView";
import { ProjectBriefStudioView } from "./components/ProjectBriefStudioView";
import { ProjectHistoryView } from "./components/ProjectHistoryView";
import { ProjectInboxView } from "./components/ProjectInboxView";
import { ProjectPreviewWorkspace } from "./components/ProjectPreviewWorkspace";
import { RepoTruthView } from "./components/RepoTruthView";
import { RequirementsTraceabilityView } from "./components/RequirementsTraceabilityView";
import { ResourceNetworkView } from "./components/ResourceNetworkView";
import { SecurityCorrectnessView } from "./components/SecurityCorrectnessView";
import { SelfBuildObservatoryView } from "./components/SelfBuildObservatoryView";
import { SoftwareGalaxyView } from "./components/SoftwareGalaxyView";
import { StabilizationCenterView } from "./components/StabilizationCenterView";
import { TenantOwnershipView } from "./components/TenantOwnershipView";
import { VerificationCenterView } from "./components/VerificationCenterView";
import {
  ObservabilityView,
  ReportsView,
  SettingsView,
  SimulationsView,
  TestRunsView,
} from "./components/SecondaryViews";
import { EnvironmentTopology } from "./components/TopologyView";
import { BottomActivityDrawer, ContextInspectorPanel } from "./components/WorkspaceShellPanels";
import { getProjectIconDataUrl, updateBrowserTabIdentity } from "./utils/favicon";

type Section =
  | "overview"
  | "projects"
  | "project-inbox"
  | "self-build"
  | "product-viewer"
  | "environments"
  | "previews"
  | "simulations"
  | "verification-center"
  | "reports"
  | "intelligence-library"
  | "software-galaxy"
  | "assembly-floor"
  | "model-observatory"
  | "agent-observatory"
  | "agy-terminal"
  | "observability"
  | "settings"
  | "evolution-timeline"
  | "stabilization-center"
  | "production-certification"
  | "security-correctness"
  | "ai-safety-reliability"
  | "evidence-over-optimism"
  | "database-changes"
  | "platform-architecture"
  | "modular-monolith"
  | "integration-design"
  | "preserve-before-replacing"
  | "repo-truth"
  | "tenant-ownership"
  | "intelligence-command"
  | "resource-network"
  | "donation-inventory-rules"
  | "movingon-lifecycle";

const NEXT_STATE: Record<string, string> = {
  REQUESTED: "VALIDATING",
  VALIDATING: "QUEUED",
  QUEUED: "PROVISIONING",
  PROVISIONING: "CONFIGURING",
  CONFIGURING: "DEPLOYING",
  DEPLOYING: "HEALTH_CHECK",
  HEALTH_CHECK: "READY",
};

type NavGroup = "Workspace" | "PoC Lab & Testing" | "Intelligence" | "System" | "Labs & Governance";

const NAV_ITEMS: { id: Section; num: string; label: string; group: NavGroup; icon: typeof LayoutDashboard }[] = [
  // Workspace
  { id: "overview", num: "01", label: "Home Portfolio", group: "Workspace", icon: LayoutDashboard },
  { id: "projects", num: "02", label: "Projects", group: "Workspace", icon: FolderKanban },
  { id: "project-inbox", num: "03", label: "Project Inbox", group: "Workspace", icon: Inbox },
  { id: "self-build", num: "04", label: "Self-Build Loop", group: "Workspace", icon: Zap },
  { id: "product-viewer", num: "05", label: "Product Viewer", group: "Workspace", icon: Monitor },
  // PoC Lab & Testing
  { id: "environments", num: "05", label: "PoC Lab", group: "PoC Lab & Testing", icon: FlaskConical },
  { id: "previews", num: "06", label: "Live Previews", group: "PoC Lab & Testing", icon: Box },
  { id: "simulations", num: "07", label: "Simulations", group: "PoC Lab & Testing", icon: Zap },
  { id: "verification-center", num: "08", label: "Verification Center", group: "PoC Lab & Testing", icon: CheckCircle2 },
  { id: "reports", num: "09", label: "Reports & Evidence", group: "PoC Lab & Testing", icon: FileText },
  // Intelligence
  { id: "intelligence-library", num: "10", label: "Intelligence Library", group: "Intelligence", icon: Library },
  { id: "software-galaxy", num: "11", label: "Software Galaxy", group: "Intelligence", icon: Globe },
  { id: "assembly-floor", num: "12", label: "Assembly Floor", group: "Intelligence", icon: Cpu },
  { id: "model-observatory", num: "13", label: "Model Observatory", group: "Intelligence", icon: Server },
  // System
  { id: "agent-observatory", num: "14", label: "Agent Observatory", group: "System", icon: Bot },
  { id: "agy-terminal", num: "15", label: "AGY Terminal", group: "System", icon: Play },
  { id: "observability", num: "16", label: "Observability", group: "System", icon: Activity },
  { id: "settings", num: "17", label: "Settings & Team", group: "System", icon: Settings },
  // Labs & Governance
  { id: "evolution-timeline", num: "18", label: "Evolution Timeline", group: "Labs & Governance", icon: Activity },
  { id: "stabilization-center", num: "19", label: "Stabilization Center", group: "Labs & Governance", icon: Shield },
  { id: "production-certification", num: "20", label: "Production Certification", group: "Labs & Governance", icon: CheckCircle2 },
  { id: "security-correctness", num: "21", label: "Security Correctness", group: "Labs & Governance", icon: Shield },
  { id: "ai-safety-reliability", num: "22", label: "AI Safety & Reliability", group: "Labs & Governance", icon: Shield },
  { id: "evidence-over-optimism", num: "23", label: "Evidence Gate", group: "Labs & Governance", icon: FileText },
  { id: "database-changes", num: "24", label: "Database Changes", group: "Labs & Governance", icon: Server },
  { id: "platform-architecture", num: "25", label: "Platform Architecture", group: "Labs & Governance", icon: Box },
  { id: "modular-monolith", num: "26", label: "Modular Monolith", group: "Labs & Governance", icon: Box },
  { id: "integration-design", num: "27", label: "Integration Design", group: "Labs & Governance", icon: Zap },
  { id: "preserve-before-replacing", num: "28", label: "Legacy Preservation", group: "Labs & Governance", icon: Shield },
  { id: "repo-truth", num: "29", label: "Repo Truth Audit", group: "Labs & Governance", icon: Search },
  { id: "tenant-ownership", num: "30", label: "Tenant Ownership", group: "Labs & Governance", icon: Shield },
  { id: "intelligence-command", num: "31", label: "Intelligence Command", group: "Labs & Governance", icon: Bot },
  { id: "resource-network", num: "32", label: "Resource Network", group: "Labs & Governance", icon: Globe },
  { id: "donation-inventory-rules", num: "33", label: "Donation & Inventory", group: "Labs & Governance", icon: FolderKanban },
  { id: "movingon-lifecycle", num: "34", label: "MovingOn Lifecycle", group: "Labs & Governance", icon: RefreshCw },
];

const MODE_VISIBLE_SECTIONS: Record<ExperienceMode, Section[]> = {
  guided: ["overview", "projects", "self-build", "environments", "previews", "reports"],
  builder: [
    "overview",
    "projects",
    "project-inbox",
    "self-build",
    "product-viewer",
    "environments",
    "previews",
    "simulations",
    "verification-center",
    "reports",
    "intelligence-library",
    "software-galaxy",
    "assembly-floor",
    "model-observatory",
    "agent-observatory",
    "agy-terminal",
  ],
  expert: NAV_ITEMS.map((item) => item.id),
};

function MiniSparkline({ color, points }: { color: string; points: string }) {
  return (
    <svg width="100%" height="28" viewBox="0 0 120 28" preserveAspectRatio="none" style={{ marginTop: 8 }}>
      <polyline fill="none" stroke={color} strokeWidth="2" points={points} />
    </svg>
  );
}

function parseSectionFromHash(): Section {
  if (typeof window === "undefined") return "overview";
  const raw = window.location.hash.replace(/^#\/?/, "").trim();
  const valid = NAV_ITEMS.some((n) => n.id === raw);
  return valid ? (raw as Section) : "overview";
}

export function App() {
  const [section, setSectionState] = useState<Section>(() => parseSectionFromHash());
  const [connectionState, setConnectionState] = useState<"connecting" | "connected" | "degraded" | "offline">("connecting");
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [quickToken, setQuickToken] = useState("");
  const [unlocking, setUnlocking] = useState(false);
  const [startingSelfBuild, setStartingSelfBuild] = useState(false);

  const handleRunAutonomousSelfBuild = async () => {
    setStartingSelfBuild(true);
    setError(null);
    setSection("self-build");
    try {
      const res = await fetch(`${API_BASE}/api/v1/inbox/self-build`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sync: false }),
      });
      if (!res.ok) {
        const msg = await res.text().catch(() => res.statusText);
        setError(`Autonomous build failed to start (${res.status}): ${msg}`);
      } else {
        setNotice("Autonomous ENVIOR Self-Build started — watch DscvrySrch, fresh PR/Roadmap, and Knowledge Library growth live below.");
        void loadAll();
      }
    } catch (err) {
      setError(err instanceof Error ? `Autonomous build error: ${err.message}` : "Autonomous build error.");
    } finally {
      setStartingSelfBuild(false);
    }
  };

  const handleQuickUnlock = async (ev: React.FormEvent) => {
    ev.preventDefault();
    const trimmed = quickToken.trim();
    if (!trimmed) return;
    setUnlocking(true);
    setError(null);
    try {
      const session = await exchangeApiTokenForSession(trimmed);
      setAuthStatus({
        auth_mode: session.auth_mode,
        authenticated: true,
        role: session.role,
        expires_at: session.expires_at,
      });
      setQuickToken("");
      setNotice(`API unlocked as ${session.role} — all write & build features are now active.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? `Unlock failed: ${err.message}` : "Unlock failed.");
    } finally {
      setUnlocking(false);
    }
  };

  const setSection = (next: Section) => {
    setSectionState(next);
    if (typeof window !== "undefined") {
      const targetHash = `#/${next}`;
      if (window.location.hash !== targetHash) {
        window.history.replaceState(null, "", targetHash);
      }
    }
  };

  useEffect(() => {
    const onHashChange = () => {
      setSectionState(parseSectionFromHash());
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [leftRailCollapsed, setLeftRailCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("envior.shell.leftRailCollapsed") === "true";
    } catch {
      return false;
    }
  });
  const [inspectorOpen, setInspectorOpen] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("envior.shell.inspectorOpen") === "true";
    } catch {
      return false;
    }
  });
  const [bottomDrawerOpen, setBottomDrawerOpen] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("envior.shell.bottomDrawerOpen") === "true";
    } catch {
      return false;
    }
  });
  const [bottomTab, setBottomTab] = useState<ShellActivityTab>("activity");

  const [projects, setProjects] = useState<Project[]>([]);
  const [environments, setEnvironments] = useState<Environment[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [templates, setTemplates] = useState<ProjectTemplate[]>([]);
  const [testRuns, setTestRuns] = useState<TestRun[]>([]);
  const [simulations, setSimulations] = useState<SimulationRun[]>([]);
  const [findings, setFindings] = useState<SecurityFinding[]>([]);
  const [reports, setReports] = useState<ValidationReport[]>([]);

  const [activeProjectId, setActiveProjectId] = useState<string>("");
  const [projectsSubTab, setProjectsSubTab] = useState<
    "registry" | "portfolio" | "brief-studio" | "requirements" | "blueprint" | "preview" | "history"
  >("brief-studio");
  const [pocLabSubTab, setPocLabSubTab] = useState<"sandboxes" | "test-runs">("sandboxes");
  const [experienceMode, setExperienceMode] = useState<ExperienceMode>("builder");
  const [selectedTopoEnvId, setSelectedTopoEnvId] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Create Project form (always starts empty with placeholders!)
  const [slug, setSlug] = useState("");
  const [projName, setProjName] = useState("");
  const [ownerTeam, setOwnerTeam] = useState("");
  const [projDesc, setProjDesc] = useState("");

  // Create Environment form
  const [envProjId, setEnvProjId] = useState("");
  const [envName, setEnvName] = useState("");
  const [envTemplate, setEnvTemplate] = useState("web-application");
  const [envType, setEnvType] = useState("sandbox");
  const [previewReloadKey, setPreviewReloadKey] = useState(0);
  const lastCompletedPrRunRef = useRef<string | null>(null);
  const sawRunnerActiveRef = useRef(false);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    if (activeProjectId && projects.length > 0 && !projects.some((p) => p.id === activeProjectId)) {
      setActiveProjectId("");
    }
  }, [projects, activeProjectId]);

  useEffect(() => {
    const activeProj = projects.find((p) => p.id === activeProjectId) ?? null;
    const secLabel = NAV_ITEMS.find((n) => n.id === section)?.label ?? "Overview";
    updateBrowserTabIdentity(activeProj, secLabel);
  }, [projects, activeProjectId, section]);

  const loadAll = () => {
    Promise.all([
      fetchProjects(),
      fetchEnvironments(),
      fetchAuditEvents(),
      fetchTemplates(),
      fetchTestRuns(),
      fetchSimulations(),
      fetchSecurityFindings(),
      fetchReports(),
    ])
      .then(([p, e, a, tpl, tr, sim, sec, rep]) => {
        setProjects(p);
        setEnvironments(e);
        setAuditEvents(a);
        setTemplates(tpl);
        setTestRuns(tr);
        setSimulations(sim);
        setFindings(sec);
        setReports(rep);
        setError(null);
        setConnectionState("connected");
      })
      .catch((err: unknown) => {
        const msg = err instanceof Error ? err.message : "Control plane unreachable";
        // Suppress transient 502/503/504 rolling-deploy gateway HTML during background polling
        if (/^(502|503|504)\b/.test(msg) || msg.includes("Bad Gateway")) {
          setConnectionState("degraded");
          return;
        }
        setConnectionState("offline");
        setError(msg);
      });
  };

  useEffect(() => {
    loadAll();
    const timer = window.setInterval(loadAll, 5000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    let active = true;
    const syncAuth = async () => {
      const status = await ensureFreshApiSession();
      if (active) setAuthStatus(status);
    };
    void syncAuth();
    const refreshTimer = window.setInterval(() => void syncAuth(), 15 * 60 * 1000);
    return () => {
      active = false;
      window.clearInterval(refreshTimer);
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function pollPrCompletion() {
      try {
        const res = await fetch(`${API_BASE}/api/v1/inbox/status`);
        if (!res.ok || cancelled) return;
        const data = (await res.json()) as {
          running?: boolean;
          total_prs?: number;
          completed_prs?: string[];
          preview_url?: string;
        };
        const total = data.total_prs ?? 0;
        const completed = Array.isArray(data.completed_prs) ? data.completed_prs : [];
        const isRunning = Boolean(data.running);
        const allDone = total > 0 && completed.length >= total && !isRunning;
        const runKey = `${total}:${completed.join(",")}`;

        if (isRunning || (total > 0 && completed.length < total)) {
          sawRunnerActiveRef.current = true;
          return;
        }

        if (allDone) {
          if (lastCompletedPrRunRef.current === null && !sawRunnerActiveRef.current) {
            // Baseline already-completed state on initial page load
            lastCompletedPrRunRef.current = runKey;
            return;
          }
          if (lastCompletedPrRunRef.current !== runKey) {
            lastCompletedPrRunRef.current = runKey;
            sawRunnerActiveRef.current = false;
            setSection("product-viewer");
            setPreviewReloadKey((k) => k + 1);
            if (typeof data.preview_url === "string" && data.preview_url) {
              window.open(data.preview_url, "_blank", "noopener,noreferrer");
            }
            setNotice(`All ${total} PRs completed — loaded live UI in Product Viewer.`);
            window.setTimeout(() => setNotice(null), 6000);
          }
        }
      } catch {
        // Local bridge offline; ignore
      }
    }

    void pollPrCompletion();
    const id = window.setInterval(() => void pollPrCompletion(), 4000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, []);

  const scopedProjects = activeProjectId
    ? projects.filter((p) => p.id === activeProjectId)
    : projects;
  const scopedEnvs = activeProjectId
    ? environments.filter((e) => e.project_id === activeProjectId)
    : environments;
  const scopedTests = activeProjectId
    ? testRuns.filter((t) => t.project_id === activeProjectId)
    : testRuns;
  const scopedSims = activeProjectId
    ? simulations.filter((s) => s.project_id === activeProjectId)
    : simulations;
  const scopedFindings = activeProjectId
    ? findings.filter((f) => f.project_id === activeProjectId)
    : findings;
  const scopedReports = activeProjectId
    ? reports.filter((r) => r.project_id === activeProjectId)
    : reports;

  const readyEnvs = scopedEnvs.filter((e) => e.state === "READY").length;
  const totalPassed = scopedTests.reduce((acc, t) => acc + t.passed_count, 0);
  const totalFailed = scopedTests.reduce((acc, t) => acc + t.failed_count, 0);
  const passRate =
    totalPassed + totalFailed > 0
      ? ((totalPassed / (totalPassed + totalFailed)) * 100).toFixed(1)
      : "100.0";
  const openFindings = scopedFindings.filter((f) => f.status === "OPEN").length;

  const notify = (msg: string) => {
    setNotice(msg);
    setTimeout(() => setNotice(null), 5000);
  };

  const handleCreateProject = async (ev: React.FormEvent) => {
    ev.preventDefault();
    try {
      const created = await createProject({
        slug: slug.trim(),
        name: projName.trim(),
        owner_team: ownerTeam.trim(),
        description: projDesc.trim(),
      });
      setSlug("");
      setProjName("");
      setOwnerTeam("");
      setProjDesc("");
      notify(`Registered project '${created.name}'.`);
      loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to create project");
    }
  };

  const handleCreateEnv = async (ev: React.FormEvent) => {
    ev.preventDefault();
    const targetPid = envProjId || activeProjectId || projects[0]?.id;
    if (!targetPid) return;
    try {
      const created = await createEnvironment({
        project_id: targetPid,
        name: envName.trim(),
        env_type: envType,
      });
      setEnvName("");
      setSelectedTopoEnvId(created.id);
      notify(`Requested environment '${created.name}'. Click 'Auto-Provision' to bring it READY.`);
      loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to create environment");
    }
  };

  const handleAdvance = async (env: Environment) => {
    const next = NEXT_STATE[env.state];
    if (!next) return;
    try {
      await transitionEnvironmentState(env.id, next);
      notify(`'${env.name}' transitioned to ${next}.`);
      loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to advance environment");
    }
  };

  const handleAutoProvision = async (env: Environment) => {
    try {
      await provisionEnvironmentAll(env.id);
      notify(`'${env.name}' provisioned to READY.`);
      loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to provision environment");
    }
  };

  const handleLifecycle = async (env: Environment, action: "stop" | "start" | "reset" | "destroy") => {
    try {
      const updated = await runEnvironmentLifecycle(env.id, action);
      notify(`'${env.name}' ${action} complete → ${updated.state}.`);
      loadAll();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : `Failed to ${action} environment`);
    }
  };

  const handleModeSwitch = (nextMode: ExperienceMode) => {
    setExperienceMode(nextMode);
    const projectKey = activeProjectId || "workspace-default";
    if (connectionState === "connected") {
      switchExperienceMode(projectKey, nextMode).catch(() => {
        /* Preserve local workflow context even if backend is temporarily unreachable */
      });
    }
  };

  const visibleNavItems = NAV_ITEMS;

  const persistShellPatch = (patch: {
    left_rail_collapsed?: boolean;
    inspector_open?: boolean;
    bottom_drawer_open?: boolean;
    bottom_active_tab?: ShellActivityTab;
    active_project_id?: string;
    active_section?: string;
  }) => {
    if (connectionState === "connected") {
      updateWorkspaceShellState(patch).catch(() => {
        /* Keep local workspace shell responsive if control plane is momentarily unavailable */
      });
    }
  };

  const toggleLeftRail = () => {
    const next = !leftRailCollapsed;
    setLeftRailCollapsed(next);
    try {
      window.localStorage.setItem("envior.shell.leftRailCollapsed", String(next));
    } catch {
      /* ignore storage errors */
    }
    persistShellPatch({ left_rail_collapsed: next });
  };

  const toggleInspector = () => {
    const next = !inspectorOpen;
    setInspectorOpen(next);
    try {
      window.localStorage.setItem("envior.shell.inspectorOpen", String(next));
    } catch {
      /* ignore storage errors */
    }
    persistShellPatch({ inspector_open: next });
  };

  const toggleBottomDrawer = () => {
    const next = !bottomDrawerOpen;
    setBottomDrawerOpen(next);
    try {
      window.localStorage.setItem("envior.shell.bottomDrawerOpen", String(next));
    } catch {
      /* ignore storage errors */
    }
    persistShellPatch({ bottom_drawer_open: next });
  };

  const handleBottomTabChange = (nextTab: ShellActivityTab) => {
    setBottomTab(nextTab);
    persistShellPatch({ bottom_active_tab: nextTab });
  };

  const activeProject = projects.find((p) => p.id === activeProjectId) ?? null;
  const activeSectionLabel = NAV_ITEMS.find((n) => n.id === section)?.label ?? "Overview";

  const paletteItems: PaletteItem[] = [
    ...NAV_ITEMS.map((item) => ({
      id: `nav-${item.id}`,
      label: `${item.num} · ${item.label}`,
      category: "Navigate",
      action: () => setSection(item.id),
    })),
    ...projects.map((p) => ({
      id: `proj-${p.id}`,
      label: `Scope Project: ${p.name}`,
      category: "Project",
      action: () => {
        setActiveProjectId(p.id);
        persistShellPatch({ active_project_id: p.id });
      },
    })),
    {
      id: "shell-inspector",
      label: inspectorOpen ? "Hide Context Inspector" : "Show Context Inspector",
      category: "Shell",
      action: toggleInspector,
    },
    {
      id: "shell-activity",
      label: bottomDrawerOpen ? "Hide Bottom Activity Drawer" : "Show Bottom Activity Drawer",
      category: "Shell",
      action: toggleBottomDrawer,
    },
  ];

  const activeTopoEnv =
    scopedEnvs.find((e) => e.id === selectedTopoEnvId) ?? scopedEnvs[0] ?? null;

  return (
    <div className="app-shell">
      <aside className={`sidebar ${leftRailCollapsed ? "collapsed" : ""}`} aria-label="Primary Navigation">
        <div className="brand-box">
          <div className="brand-title">
            <div className="brand-logo" aria-label="Envior">
              <svg width="16" height="16" viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
                <path d="M8 6h16v4.5H13.5v4h9.5v4.5h-9.5v4.5H24V28H8V6z" fill="#f7f5f0" />
              </svg>
            </div>
            {!leftRailCollapsed && (
              <div>
                <div>Envior</div>
                <div style={{ fontSize: 11, fontWeight: 500, color: "var(--text-muted)", display: "flex", alignItems: "center", gap: 5 }}>
                  <span className={`status-dot ${error ? "offline" : "online"}`} />
                  {error ? "Disconnected" : "Platform online"}
                </div>
              </div>
            )}
          </div>
          <button
            type="button"
            className="btn btn-sm"
            onClick={toggleLeftRail}
            title={leftRailCollapsed ? "Expand navigation rail" : "Collapse navigation rail"}
            aria-label={leftRailCollapsed ? "Expand navigation rail" : "Collapse navigation rail"}
          >
            {leftRailCollapsed ? <PanelLeftOpen size={13} /> : <PanelLeftClose size={13} />}
          </button>
        </div>

        {(["Workspace", "PoC Lab & Testing", "Intelligence", "System", "Labs & Governance"] as NavGroup[]).map((group) => {
          const groupItems = visibleNavItems.filter((item) => item.group === group);
          if (groupItems.length === 0) return null;
          return (
            <div key={group} style={{ display: "flex", flexDirection: "column", gap: 2, marginBottom: 8 }}>
              {!leftRailCollapsed && <div className="nav-section-label">{group}</div>}
              {groupItems.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`nav-item ${section === item.id ? "active" : ""}`}
                    onClick={() => {
                      setSection(item.id);
                      persistShellPatch({ active_section: item.id });
                    }}
                    title={item.label}
                  >
                    <span style={{ display: "flex", alignItems: "center", gap: 9 }}>
                      <Icon size={15} />
                      {!leftRailCollapsed && item.label}
                    </span>
                  </button>
                );
              })}
            </div>
          );
        })}

        {!leftRailCollapsed && (
          <div style={{ marginTop: "auto", padding: "12px 10px 4px", borderTop: "1px solid var(--border-subtle)", fontSize: 11, color: "var(--text-muted)" }}>
            <div>AWS Region: <code>us-west-2</code></div>
            <div style={{ marginTop: 2 }}>Orchestrator: <code>ECS Fargate</code></div>
          </div>
        )}
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div style={{ display: "flex", alignItems: "center", gap: 10, flex: 1, minWidth: 0 }}>
            <Box size={16} color="var(--accent)" />
            <select
              className="select"
              style={{ minWidth: 190 }}
              value={activeProjectId}
              onChange={(e) => {
                setActiveProjectId(e.target.value);
                persistShellPatch({ active_project_id: e.target.value });
              }}
            >
              <option value="">All Workspace Projects ({projects.length})</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  Project: {p.name}
                </option>
              ))}
            </select>
            <nav className="shell-breadcrumb" aria-label="Breadcrumb">
              <span>{activeProject ? activeProject.name : "Workspace"}</span>
              <span>/</span>
              <strong>{activeSectionLabel}</strong>
            </nav>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <button
              type="button"
              className={`btn btn-sm ${section === "self-build" ? "btn-primary" : ""}`}
              onClick={() => setSection("self-build")}
              title="Open Autonomous Self-Build & Discovery Loop"
            >
              <Zap size={13} /> Self-Build Loop
            </button>
            {authStatus && !authStatus.authenticated && (
              <button
                type="button"
                className="btn btn-sm"
                style={{ borderColor: "var(--amber)", color: "var(--amber)" }}
                onClick={() => setSection("settings")}
                title="API Bearer token required for write actions — click to connect"
              >
                <Shield size={13} /> Unlock API
              </button>
            )}
            <CommandPalette items={paletteItems} />
            <button
              type="button"
              className={`btn btn-sm ${inspectorOpen ? "btn-primary" : ""}`}
              onClick={toggleInspector}
              title="Toggle Context Inspector"
            >
              <PanelRight size={13} /> Inspector
            </button>
            <button
              type="button"
              className={`btn btn-sm ${bottomDrawerOpen ? "btn-primary" : ""}`}
              onClick={toggleBottomDrawer}
              title="Toggle Bottom Activity Drawer"
            >
              <PanelBottom size={13} /> Activity
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setAssistantOpen(true)}>
              <Bot size={14} /> AI Lab Assistant
            </button>
            <button type="button" className="btn btn-sm" onClick={loadAll} title="Refresh telemetry">
              <RefreshCw size={13} />
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
              title="Toggle light/dark theme"
            >
              {theme === "dark" ? <Sun size={13} /> : <Moon size={13} />}
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => void handleRunAutonomousSelfBuild()}
              disabled={startingSelfBuild}
              title="Run Autonomous DscvrySrch -> Fresh PR & Roadmap -> ENVIOR Self-Build -> Knowledge Library Growth"
              style={{
                background: "linear-gradient(135deg, #10b981, #059669)",
                color: "#ffffff",
                borderColor: "#10b981",
                fontWeight: 700,
              }}
            >
              <Play size={13} /> {startingSelfBuild ? "Starting..." : "Run Autonomous Build"}
            </button>
          </div>
        </header>

        <div className="workspace-body">
        <main className="content">
          {authStatus && authStatus.auth_mode === "token" && !authStatus.authenticated && (
            <form
              onSubmit={handleQuickUnlock}
              className="card"
              style={{
                borderColor: "var(--amber)",
                background: "rgba(245, 158, 11, 0.08)",
                marginBottom: 16,
                display: "flex",
                alignItems: "center",
                gap: 10,
                flexWrap: "wrap",
                fontSize: 13,
              }}
            >
              <Shield size={16} color="var(--amber)" />
              <span style={{ flex: 1, minWidth: 220 }}>
                <strong>Read-only mode:</strong> Enter your ENVIOR API token to enable creating/editing projects, environments, builds, and simulations.
              </span>
              <input
                type="password"
                value={quickToken}
                onChange={(e) => setQuickToken(e.target.value)}
                placeholder="Paste ENVIOR_API_TOKEN"
                style={{ width: 220, padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)", fontSize: 12 }}
              />
              <button type="submit" className="btn btn-primary btn-sm" disabled={unlocking || !quickToken.trim()}>
                {unlocking ? "Unlocking..." : "Unlock All Features"}
              </button>
            </form>
          )}
          {error && (
            <div className="card" style={{ borderColor: "var(--rose)", background: "var(--rose-soft)", marginBottom: 16, fontSize: 13 }}>
              {error}
            </div>
          )}
          {notice && (
            <div className="card" style={{ borderColor: "var(--emerald)", background: "var(--emerald-soft)", marginBottom: 16, fontSize: 13 }}>
              {notice}
            </div>
          )}

          {section === "overview" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
              <HomePortfolioPanel
                onSelectProject={(projectId) => {
                  setActiveProjectId(projectId);
                  setSection("environments");
                }}
              />
              <BentoOverview
                projects={projects}
                environments={environments}
                onNavigate={(target) => setSection(target)}
              />
            </div>
          )}
          {false && section === "overview" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                <div>
                  <h1 style={{ margin: 0, fontSize: 24 }}>Workspace Overview</h1>
                  <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
                    Monitor isolated project sandboxes, automated test runs, chaos simulations, and release readiness.
                  </p>
                </div>
                <span className={`badge ${error ? "badge-rose" : "badge-emerald"}`}>
                  <CheckCircle2 size={12} /> {error ? "Disconnected" : "Operational"}
                </span>
              </div>

              <div className="kpi-grid">
                <div className="card">
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Projects</div>
                  <div style={{ fontSize: 30, fontWeight: 700, marginTop: 4 }}>{scopedProjects.length}</div>
                  <div style={{ fontSize: 12, color: "var(--emerald)" }}>Registered workloads</div>
                  <MiniSparkline color="#111111" points="0,24 25,20 55,14 85,16 120,6" />
                </div>
                <div className="card">
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Environments</div>
                  <div style={{ fontSize: 30, fontWeight: 700, marginTop: 4 }}>{scopedEnvs.length}</div>
                  <div style={{ fontSize: 12, color: "var(--sky)" }}>{readyEnvs} currently READY</div>
                  <MiniSparkline color="#6b4226" points="0,22 30,18 60,12 90,10 120,8" />
                </div>
                <div className="card">
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Test Success Rate</div>
                  <div style={{ fontSize: 30, fontWeight: 700, marginTop: 4 }}>{passRate}%</div>
                  <div style={{ fontSize: 12, color: "var(--emerald)" }}>{totalPassed} passed · {totalFailed} failed</div>
                  <MiniSparkline color="#524d47" points="0,18 30,12 60,10 90,7 120,5" />
                </div>
                <div className="card">
                  <div style={{ fontSize: 12, color: "var(--text-muted)" }}>Security Findings</div>
                  <div style={{ fontSize: 30, fontWeight: 700, marginTop: 4, color: openFindings ? "var(--amber)" : "var(--emerald)" }}>
                    {openFindings}
                  </div>
                  <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Open · requires review</div>
                  <MiniSparkline color="#8b5a2b" points="0,10 35,14 70,12 100,18 120,20" />
                </div>
              </div>

              <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
                <div>
                  <strong style={{ fontSize: 14 }}>Quick Actions — Start Working in the Lab</strong>
                  <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginTop: 2 }}>
                    Jump directly into creating a sandbox, running tests, injecting chaos, or generating evidence.
                  </div>
                </div>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <button className="btn btn-primary btn-sm" onClick={() => setSection("environments")}>
                    <Plus size={13} /> New Environment
                  </button>
                  <button className="btn btn-sm" onClick={() => { setPocLabSubTab("test-runs"); setSection("environments"); }}>
                    <FlaskConical size={13} /> Run Tests
                  </button>
                  <button className="btn btn-sm" onClick={() => setSection("simulations")}>
                    <Zap size={13} /> Run Simulation
                  </button>
                  <button className="btn btn-sm" onClick={() => setSection("reports")}>
                    <FileText size={13} /> Generate Report
                  </button>
                </div>
              </div>

              <div className="grid-2">
                <div className="card">
                  <strong style={{ fontSize: 14, display: "block", marginBottom: 12 }}>Recent Activity</strong>
                  {scopedTests.length === 0 && scopedSims.length === 0 ? (
                    <div style={{ fontSize: 13, color: "var(--text-muted)", lineHeight: 1.6 }}>
                      No test runs or chaos simulations executed yet. Pick a project above and click{" "}
                      <strong>Run Tests</strong> or <strong>Run Simulation</strong> to populate live results.
                    </div>
                  ) : (
                    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                      {scopedTests.slice(0, 3).map((t) => (
                        <div key={t.id} style={{ paddingBottom: 10, borderBottom: "1px solid var(--border-subtle)" }}>
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <strong style={{ fontSize: 13 }}>
                              {projects.find((p) => p.id === t.project_id)?.name} — {t.category} tests {t.status.toLowerCase()}
                            </strong>
                            <span className={`badge ${t.status === "PASSED" ? "badge-emerald" : "badge-rose"}`}>{t.status}</span>
                          </div>
                          <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 3 }}>{t.summary}</div>
                        </div>
                      ))}
                      {scopedSims.slice(0, 2).map((s) => (
                        <div key={s.id} style={{ paddingBottom: 10, borderBottom: "1px solid var(--border-subtle)" }}>
                          <div style={{ display: "flex", justifyContent: "space-between" }}>
                            <strong style={{ fontSize: 13 }}>
                              {projects.find((p) => p.id === s.project_id)?.name} — {s.scenario}
                            </strong>
                            <span className="badge badge-amber">Resilience {s.resilience_score}</span>
                          </div>
                          <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 3 }}>{s.impact_summary}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {activeTopoEnv ? (
                  <EnvironmentTopology
                    env={activeTopoEnv}
                    projectName={projects.find((p) => p.id === activeTopoEnv.project_id)?.name ?? "Project"}
                  />
                ) : (
                  <div className="card">No environments provisioned yet.</div>
                )}
              </div>
            </div>
          )}

          {section === "projects" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                <div>
                  <h1 style={{ margin: 0, fontSize: 22 }}>Projects — Workload Registry</h1>
                  <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
                    Every application gets an isolated workspace with its own environments, tests, security findings, and reports.
                  </p>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <button
                    className={`btn btn-sm ${projectsSubTab === "portfolio" ? "btn-primary" : ""}`}
                    onClick={() => setProjectsSubTab("portfolio")}
                  >
                    Portfolio
                  </button>
                  <button
                    className={`btn btn-sm ${projectsSubTab === "brief-studio" ? "btn-primary" : ""}`}
                    onClick={() => setProjectsSubTab("brief-studio")}
                  >
                    Project Brief Studio
                  </button>
                  <button
                    className={`btn btn-sm ${projectsSubTab === "requirements" ? "btn-primary" : ""}`}
                    onClick={() => setProjectsSubTab("requirements")}
                  >
                    Requirements
                  </button>
                  <button
                    className={`btn btn-sm ${projectsSubTab === "blueprint" ? "btn-primary" : ""}`}
                    onClick={() => setProjectsSubTab("blueprint")}
                  >
                    Blueprint
                  </button>
                  <button
                    className={`btn btn-sm ${projectsSubTab === "preview" ? "btn-primary" : ""}`}
                    onClick={() => setProjectsSubTab("preview")}
                  >
                    Preview
                  </button>
                  <button
                    className={`btn btn-sm ${projectsSubTab === "history" ? "btn-primary" : ""}`}
                    onClick={() => setProjectsSubTab("history")}
                  >
                    History
                  </button>
                  <button
                    className={`btn btn-sm ${projectsSubTab === "registry" ? "btn-primary" : ""}`}
                    onClick={() => setProjectsSubTab("registry")}
                  >
                    Workload Registry ({projects.length})
                  </button>
                  {projectsSubTab === "registry" && (
                    <>
                      <Search size={14} color="var(--text-muted)" />
                      <input
                        className="input"
                        placeholder="Filter projects..."
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                      />
                    </>
                  )}
                </div>
              </div>

              {projectsSubTab === "portfolio" && (
                <HomePortfolioPanel
                  onSelectProject={(projectId: string, tab?: ProjectWorkspaceTab) => {
                    setActiveProjectId(projectId);
                    if (tab === "requirements") setProjectsSubTab("requirements");
                    else if (tab === "blueprint") setProjectsSubTab("blueprint");
                    else if (tab === "preview") setProjectsSubTab("preview");
                    else if (tab === "history") setProjectsSubTab("history");
                    else if (tab === "verification") {
                      setPocLabSubTab("test-runs");
                      setSection("environments");
                    }
                    else if (tab === "settings") setSection("settings");
                    else setProjectsSubTab("brief-studio");
                  }}
                />
              )}

              {projectsSubTab === "brief-studio" && (
                <ProjectBriefStudioView
                  activeProjectId={activeProjectId}
                  onNotify={notify}
                  onError={setError}
                />
              )}

              {projectsSubTab === "requirements" && (
                <RequirementsTraceabilityView
                  projectId={activeProjectId || projects[0]?.id || "default-project"}
                />
              )}

              {projectsSubTab === "blueprint" && (
                <BlueprintView
                  projectId={activeProjectId || projects[0]?.id || "default-project"}
                />
              )}

              {projectsSubTab === "preview" && (
                <ProjectPreviewWorkspace
                  projectId={activeProjectId || projects[0]?.id || "default-project"}
                  mode={experienceMode}
                  onNotify={notify}
                  onError={setError}
                />
              )}

              {projectsSubTab === "history" && (
                <ProjectHistoryView
                  projectId={activeProjectId || projects[0]?.id || "default-project"}
                  mode={experienceMode}
                />
              )}

              {projectsSubTab === "registry" && (
              <>
              <div className="card">
                <strong style={{ fontSize: 13, display: "block", marginBottom: 10 }}>Register New Project</strong>
                <form onSubmit={handleCreateProject} style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <input className="input" placeholder="slug (e.g. my-service)" value={slug} onChange={(e) => setSlug(e.target.value)} required />
                  <input className="input" placeholder="project name" value={projName} onChange={(e) => setProjName(e.target.value)} required />
                  <input className="input" placeholder="owner team (e.g. platform)" value={ownerTeam} onChange={(e) => setOwnerTeam(e.target.value)} required />
                  <input className="input" style={{ minWidth: 220 }} placeholder="short description" value={projDesc} onChange={(e) => setProjDesc(e.target.value)} />
                  <button className="btn btn-primary" type="submit">
                    <Plus size={14} /> Create Project
                  </button>
                </form>
              </div>

              <div className="grid-3">
                {projects
                  .filter((p) => !searchQuery || p.name.toLowerCase().includes(searchQuery.toLowerCase()) || p.slug.includes(searchQuery.toLowerCase()))
                  .map((p) => {
                    const pEnvs = environments.filter((e) => e.project_id === p.id);
                    const pReady = pEnvs.filter((e) => e.state === "READY").length;
                    return (
                      <div key={p.id} className="card card-hover" style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 12 }}>
                        <div>
                          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                              <img src={getProjectIconDataUrl(p)} alt="" width={24} height={24} style={{ borderRadius: 6 }} />
                              <strong style={{ fontSize: 16 }}>{p.name}</strong>
                            </div>
                            <code style={{ fontSize: 11, color: "var(--text-muted)" }}>{p.slug}</code>
                          </div>
                          <p style={{ margin: "6px 0 0", fontSize: 12.5, color: "var(--text-secondary)", lineHeight: 1.5 }}>
                            <strong style={{ color: "var(--text-primary)" }}>What it does:</strong>{" "}
                            {p.description || "Isolated POC workload built by ENVIOR Software Foundry."}
                          </p>
                        </div>
                        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6, flexWrap: "wrap", paddingTop: 10, borderTop: "1px solid var(--border-subtle)" }}>
                          <span className="badge badge-emerald">
                            {pReady}/{pEnvs.length || 1} Sandboxes Ready
                          </span>
                          <div style={{ display: "flex", gap: 6 }}>
                            <button
                              className="btn btn-sm"
                              style={{ color: "#f87171", borderColor: "rgba(248,113,113,0.4)" }}
                              onClick={async () => {
                                if (!window.confirm(`Delete project "${p.name}" (${p.slug})?`)) return;
                                try {
                                  await deleteProject(p.id);
                                  setProjects((prev) => prev.filter((item) => item.id !== p.id));
                                  if (activeProjectId === p.id) setActiveProjectId("");
                                  notify(`Deleted project "${p.name}" from registry.`);
                                } catch (e: unknown) {
                                  setError(e instanceof Error ? e.message : `Failed to delete ${p.name}`);
                                }
                              }}
                              title={`Delete ${p.slug}`}
                            >
                              Delete
                            </button>
                            <button
                              className="btn btn-sm"
                              onClick={() => {
                                setActiveProjectId(p.id);
                                setSection("environments");
                              }}
                            >
                              Open Workspace →
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
              </div>
              </>
              )}
            </div>
          )}

          {section === "environments" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
                <div>
                  <h1 style={{ margin: 0, fontSize: 22 }}>PoC Lab — Sandboxes &amp; Production Testing</h1>
                  <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 13 }}>
                    Provision isolated sandboxes and run professional-grade automated tests on any new project or update.
                  </p>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <button
                    type="button"
                    className={`btn btn-sm ${pocLabSubTab === "sandboxes" ? "btn-primary" : ""}`}
                    onClick={() => setPocLabSubTab("sandboxes")}
                  >
                    <Server size={13} /> Sandboxes &amp; Topology ({scopedEnvs.length})
                  </button>
                  <button
                    type="button"
                    className={`btn btn-sm ${pocLabSubTab === "test-runs" ? "btn-primary" : ""}`}
                    onClick={() => setPocLabSubTab("test-runs")}
                  >
                    <FlaskConical size={13} /> Automated Test Suite ({scopedTests.length})
                  </button>
                </div>
              </div>

              {pocLabSubTab === "test-runs" ? (
                <TestRunsView
                  environments={scopedEnvs}
                  projects={projects}
                  testRuns={scopedTests}
                  onRefresh={loadAll}
                  onNotify={notify}
                  onError={setError}
                />
              ) : (
              <>
              <div className="grid-2">
                <div className="card">
                  <strong style={{ fontSize: 14, display: "block", marginBottom: 12 }}>Create Isolated Environment</strong>
                  <form onSubmit={handleCreateEnv} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    <select className="select" value={envProjId || activeProjectId || projects[0]?.id || ""} onChange={(e) => setEnvProjId(e.target.value)}>
                      {projects.map((p) => (
                        <option key={p.id} value={p.id}>{p.name}</option>
                      ))}
                    </select>
                    <select className="select" value={envTemplate} onChange={(e) => setEnvTemplate(e.target.value)}>
                      {templates.length > 0 ? (
                        templates.map((t) => (
                          <option key={t.id} value={t.slug}>{t.name} (v{t.version})</option>
                        ))
                      ) : (
                        <option value="web-application">Full-Stack SaaS Application</option>
                      )}
                    </select>
                    <div style={{ display: "flex", gap: 8 }}>
                      <input className="input" style={{ flex: 1 }} placeholder="environment name (e.g. pr-42-sandbox)" value={envName} onChange={(e) => setEnvName(e.target.value)} required />
                      <select className="select" value={envType} onChange={(e) => setEnvType(e.target.value)}>
                        <option value="sandbox">Dedicated Sandbox</option>
                        <option value="ephemeral">Ephemeral PR</option>
                        <option value="isolated">High-Isolation Account</option>
                      </select>
                    </div>
                    <button className="btn btn-primary" type="submit" disabled={projects.length === 0}>
                      <Play size={14} /> Request &amp; Provision Environment
                    </button>
                  </form>
                </div>

                <div className="card">
                  <strong style={{ fontSize: 14, display: "block", marginBottom: 8 }}>Provisioning Preview</strong>
                  <p style={{ margin: "0 0 10px", fontSize: 12.5, color: "var(--text-secondary)" }}>
                    Template <code>{envTemplate}</code> automatically provisions:
                  </p>
                  <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13, color: "var(--text-secondary)", lineHeight: 1.8 }}>
                    <li>Dedicated OpenTofu workspace &amp; isolated VPC security group</li>
                    <li>ECS Fargate application + FastAPI backend container</li>
                    <li>Encrypted RDS PostgreSQL schema &amp; Secrets Manager credentials</li>
                    <li>SQS worker queue + CloudWatch observability stream</li>
                  </ul>
                </div>
              </div>

              {activeTopoEnv && (
                <EnvironmentTopology
                  env={activeTopoEnv}
                  projectName={projects.find((p) => p.id === activeTopoEnv.project_id)?.name ?? "Project"}
                />
              )}

              <div className="card" style={{ padding: 0, overflowX: "auto" }}>
                <table className="table">
                  <thead>
                    <tr>
                      <th>Environment</th>
                      <th>Project</th>
                      <th>Isolation / Region</th>
                      <th>State</th>
                      <th>Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {scopedEnvs.map((e) => (
                      <tr key={e.id} style={{ background: activeTopoEnv?.id === e.id ? "var(--accent-soft)" : undefined }}>
                        <td>
                          <strong>{e.name}</strong>
                        </td>
                        <td>{projects.find((p) => p.id === e.project_id)?.name ?? "—"}</td>
                        <td><code>{e.env_type}</code> · {e.region}</td>
                        <td>
                          <span className={`badge ${e.state === "READY" ? "badge-emerald" : "badge-amber"}`}>
                            {e.state}
                          </span>
                        </td>
                        <td style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                          <button type="button" className="btn btn-sm" onClick={() => setSelectedTopoEnvId(e.id)}>
                            Inspect
                          </button>
                          {NEXT_STATE[e.state] && (
                            <>
                              <button type="button" className="btn btn-sm" onClick={() => void handleAdvance(e)}>
                                Step → {NEXT_STATE[e.state]}
                              </button>
                              <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleAutoProvision(e)}>
                                Auto-Provision READY
                              </button>
                            </>
                          )}
                          {e.state === "READY" && (
                            <>
                              <button type="button" className="btn btn-sm" onClick={() => void handleLifecycle(e, "stop")}>
                                Stop
                              </button>
                              <button type="button" className="btn btn-sm" onClick={() => void handleLifecycle(e, "reset")}>
                                Reset
                              </button>
                              <button type="button" className="btn btn-sm" onClick={() => void handleLifecycle(e, "destroy")}>
                                Destroy
                              </button>
                            </>
                          )}
                          {e.state === "STOPPED" && (
                            <>
                              <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleLifecycle(e, "start")}>
                                Start
                              </button>
                              <button type="button" className="btn btn-sm" onClick={() => void handleLifecycle(e, "destroy")}>
                                Destroy
                              </button>
                            </>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              </>
              )}
            </div>
          )}

          {section === "simulations" && (
            <SimulationsView
              environments={scopedEnvs}
              projects={projects}
              simulations={scopedSims}
              onRefresh={loadAll}
              onNotify={notify}
              onError={setError}
            />
          )}

          {section === "observability" && (
            <ObservabilityView environments={scopedEnvs} auditEvents={auditEvents} />
          )}

          {section === "reports" && (
            <ReportsView
              projects={scopedProjects}
              reports={scopedReports}
              onRefresh={loadAll}
              onNotify={notify}
              onError={setError}
            />
          )}

          {section === "settings" && (
            <SettingsView
              onAuthChange={(nextStatus) => {
                setAuthStatus(nextStatus);
                if (nextStatus?.authenticated) {
                  void loadAll();
                }
              }}
            />
          )}
          {section === "previews" && (
            <PreviewsView onNotify={(msg) => setNotice(msg)} onError={(msg) => setError(msg)} />
          )}
          {section === "verification-center" && (
            <VerificationCenterView projectId={activeProject?.id ?? projects[0]?.id ?? "envior"} />
          )}
          {section === "model-observatory" && <ModelObservatoryView />}
          {section === "product-viewer" && (
            <ProductViewerView
              activeProject={projects.find((p) => p.id === activeProjectId) ?? null}
              projects={projects}
              autoReloadKey={previewReloadKey}
            />
          )}
          {section === "project-inbox" && <ProjectInboxView />}
          {section === "self-build" && <SelfBuildObservatoryView />}
          {section === "software-galaxy" && <SoftwareGalaxyView />}
          {section === "intelligence-library" && <IntelligenceLibraryView />}
          {section === "assembly-floor" && <AssemblyFloorView />}
          {section === "agent-observatory" && <AgentObservatoryView />}
          {section === "agy-terminal" && <AgyTerminalView />}
          {section === "evolution-timeline" && <EvolutionTimelineView events={auditEvents} />}
          {section === "stabilization-center" && <StabilizationCenterView />}
          {section === "production-certification" && <ProductionCertificationView />}
          {section === "security-correctness" && <SecurityCorrectnessView />}
          {section === "ai-safety-reliability" && <AiSafetyReliabilityView />}
          {section === "evidence-over-optimism" && <EvidenceOverOptimismView />}
          {section === "database-changes" && <DatabaseChangesView />}
          {section === "platform-architecture" && <PlatformArchitectureView />}
          {section === "modular-monolith" && <ModularMonolithView />}
          {section === "integration-design" && <IntegrationDesignView />}
          {section === "preserve-before-replacing" && <PreserveBeforeReplacingView />}
          {section === "repo-truth" && <RepoTruthView />}
          {section === "tenant-ownership" && <TenantOwnershipView />}
          {section === "intelligence-command" && <IntelligenceCommandCenterView />}
          {section === "resource-network" && <ResourceNetworkView />}
          {section === "donation-inventory-rules" && <DonationInventoryRulesView />}
          {section === "movingon-lifecycle" && <MovingOnLifecycleView />}
        </main>

        <ContextInspectorPanel
          open={inspectorOpen}
          onClose={toggleInspector}
          activeProject={activeProject}
          activeEnv={activeTopoEnv}
          sectionLabel={activeSectionLabel}
          scopedEnvsCount={scopedEnvs.length}
          scopedTests={scopedTests}
          openFindingsCount={openFindings}
          onNavigate={(target) => setSection(target as Section)}
        />
        </div>

        <BottomActivityDrawer
          open={bottomDrawerOpen}
          activeTab={bottomTab}
          onToggle={toggleBottomDrawer}
          onTabChange={handleBottomTabChange}
          connectionState={connectionState}
          onReconnect={loadAll}
          auditEvents={auditEvents}
          testRuns={scopedTests}
          simulations={scopedSims}
          notice={notice}
          error={error}
          onNavigate={(target) => setSection(target as Section)}
        />
      </div>

      <AssistantDrawer
        open={assistantOpen}
        onClose={() => setAssistantOpen(false)}
        projects={projects}
        activeProjectId={activeProjectId}
      />
    </div>
  );
}
