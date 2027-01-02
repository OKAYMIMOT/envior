import { type ReactNode, useState } from "react";
import { Bot, Box, CheckCircle2, FileText, FlaskConical, Play, Zap } from "lucide-react";
import type {
  Environment,
  Project,
  SimulationRun,
  ValidationReport,
} from "../api/client";
import { AgentObservatoryView } from "./AgentObservatoryView";
import { AgyTerminalView } from "./AgyTerminalView";
import { PreviewsView } from "./PreviewsView";
import { ReportsView, SimulationsView } from "./SecondaryViews";
import { VerificationCenterView } from "./VerificationCenterView";

export type OperationsTab =
  | "environments"
  | "previews"
  | "simulations"
  | "verification"
  | "reports"
  | "agents"
  | "terminal";

interface OperationsHubProps {
  initialTab?: OperationsTab;
  environmentsPanel: ReactNode;
  projects: Project[];
  scopedProjects: Project[];
  environments: Environment[];
  simulations: SimulationRun[];
  reports: ValidationReport[];
  activeProjectId: string;
  onRefresh: () => void;
  onNotify: (msg: string) => void;
  onError: (msg: string) => void;
}

export function OperationsHubView({
  initialTab = "environments",
  environmentsPanel,
  projects,
  scopedProjects,
  environments,
  simulations,
  reports,
  activeProjectId,
  onRefresh,
  onNotify,
  onError,
}: OperationsHubProps) {
  const [tab, setTab] = useState<OperationsTab>(initialTab);

  const tabs: { id: OperationsTab; label: string; icon: typeof FlaskConical }[] = [
    { id: "environments", label: "Environments & Tests", icon: FlaskConical },
    { id: "previews", label: "Live Previews", icon: Box },
    { id: "simulations", label: "Simulations", icon: Zap },
    { id: "verification", label: "Verification Gates", icon: CheckCircle2 },
    { id: "reports", label: "Reports & Security", icon: FileText },
    { id: "agents", label: "Agent Observatory", icon: Bot },
    { id: "terminal", label: "Live Terminal", icon: Play },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card" style={{ padding: "10px 14px", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        {tabs.map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              className={`btn btn-sm ${active ? "btn-primary" : ""}`}
              onClick={() => setTab(t.id)}
              style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              <Icon size={14} /> {t.label}
            </button>
          );
        })}
      </div>

      {tab === "environments" && environmentsPanel}
      {tab === "previews" && <PreviewsView onNotify={onNotify} onError={onError} />}
      {tab === "simulations" && (
        <SimulationsView
          projects={projects}
          environments={environments}
          simulations={simulations}
          onRefresh={onRefresh}
          onNotify={onNotify}
          onError={onError}
        />
      )}
      {tab === "verification" && <VerificationCenterView projectId={activeProjectId} />}
      {tab === "reports" && (
        <ReportsView
          projects={scopedProjects}
          reports={reports}
          onRefresh={onRefresh}
          onNotify={onNotify}
          onError={onError}
        />
      )}
      {tab === "agents" && <AgentObservatoryView />}
      {tab === "terminal" && (
        <AgyTerminalView
          projects={projects}
          activeProjectSlug={projects.find((p) => p.id === activeProjectId)?.slug ?? ""}
          onRunComplete={onRefresh}
        />
      )}
    </div>
  );
}
