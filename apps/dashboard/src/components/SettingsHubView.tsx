import { useEffect, useState } from "react";
import { Activity, Cpu, RefreshCw, Settings, Shield } from "lucide-react";
import { getApiToken, type AuditEvent, type AuthStatus, type Environment } from "../api/client";
import { AiSafetyReliabilityView } from "./AiSafetyReliabilityView";
import { DatabaseChangesView } from "./DatabaseChangesView";
import { DonationInventoryRulesView } from "./DonationInventoryRulesView";
import { EvidenceOverOptimismView } from "./EvidenceOverOptimismView";
import { EvolutionTimelineView } from "./EvolutionTimelineView";
import { IntegrationDesignView } from "./IntegrationDesignView";
import { IntelligenceCommandCenterView } from "./IntelligenceCommandCenterView";
import { ModularMonolithView } from "./ModularMonolithView";
import { MovingOnLifecycleView } from "./MovingOnLifecycleView";
import { PlatformArchitectureView } from "./PlatformArchitectureView";
import { PreserveBeforeReplacingView } from "./PreserveBeforeReplacingView";
import { ProductionCertificationView } from "./ProductionCertificationView";
import { RepoTruthView } from "./RepoTruthView";
import { ResourceNetworkView } from "./ResourceNetworkView";
import { ObservabilityView, SettingsView } from "./SecondaryViews";
import { SecurityCorrectnessView } from "./SecurityCorrectnessView";
import { StabilizationCenterView } from "./StabilizationCenterView";
import { TenantOwnershipView } from "./TenantOwnershipView";

type SettingsTab = "settings" | "local-ai" | "observability" | "diagnostics";

interface BridgeHealth {
  status: string;
  ollama_reachable: boolean;
  ollama_models: string[];
  repos: Record<string, string>;
}

const DIAGNOSTIC_PANELS = [
  { id: "evolution-timeline", label: "Evolution Timeline" },
  { id: "stabilization-center", label: "Stabilization Center" },
  { id: "production-certification", label: "Production Certification" },
  { id: "security-correctness", label: "Security Correctness" },
  { id: "ai-safety-reliability", label: "AI Safety & Reliability" },
  { id: "evidence-over-optimism", label: "Evidence Gate" },
  { id: "database-changes", label: "Database Changes" },
  { id: "platform-architecture", label: "Platform Architecture" },
  { id: "modular-monolith", label: "Modular Monolith" },
  { id: "integration-design", label: "Integration Design" },
  { id: "preserve-before-replacing", label: "Legacy Preservation" },
  { id: "repo-truth", label: "Repo Truth Audit" },
  { id: "tenant-ownership", label: "Tenant Ownership" },
  { id: "intelligence-command", label: "Intelligence Command" },
  { id: "resource-network", label: "Resource Network" },
  { id: "donation-inventory-rules", label: "Donation & Inventory" },
  { id: "movingon-lifecycle", label: "MovingOn Lifecycle" },
] as const;

export function SettingsHubView({
  environments,
  auditEvents,
  onAuthChange,
}: {
  environments: Environment[];
  auditEvents: AuditEvent[];
  onAuthChange: (status: AuthStatus | null) => void;
}) {
  const [tab, setTab] = useState<SettingsTab>("settings");
  const [diagId, setDiagId] = useState<string>("evolution-timeline");
  const [bridgeUrl, setBridgeUrl] = useState("http://127.0.0.1:8787");
  const [bridgeHealth, setBridgeHealth] = useState<BridgeHealth | null>(null);
  const [bridgeErr, setBridgeErr] = useState<string>("");
  const [checkingBridge, setCheckingBridge] = useState(false);

  async function probeBridge() {
    setCheckingBridge(true);
    setBridgeErr("");
    try {
      const token = getApiToken();
      const res = await fetch(`${bridgeUrl.replace(/\/$/, "")}/health`, {
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setBridgeHealth((await res.json()) as BridgeHealth);
    } catch (err) {
      setBridgeHealth(null);
      setBridgeErr(
        err instanceof Error
          ? `Local AI Bridge offline (${err.message}). Start locally: python scripts/envior_local_bridge.py`
          : "Local AI Bridge offline."
      );
    } finally {
      setCheckingBridge(false);
    }
  }

  useEffect(() => {
    if (tab === "local-ai") {
      void probeBridge();
    }
  }, [tab]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card" style={{ padding: "10px 14px", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <button
          type="button"
          className={`btn btn-sm ${tab === "settings" ? "btn-primary" : ""}`}
          onClick={() => setTab("settings")}
        >
          <Settings size={14} /> Auth, RBAC &amp; Cloud
        </button>
        <button
          type="button"
          className={`btn btn-sm ${tab === "local-ai" ? "btn-primary" : ""}`}
          onClick={() => setTab("local-ai")}
        >
          <Cpu size={14} /> Local AI Engine ($0 Ollama)
        </button>
        <button
          type="button"
          className={`btn btn-sm ${tab === "observability" ? "btn-primary" : ""}`}
          onClick={() => setTab("observability")}
        >
          <Activity size={14} /> Observability &amp; Audit Log
        </button>
        <button
          type="button"
          className={`btn btn-sm ${tab === "diagnostics" ? "btn-primary" : ""}`}
          onClick={() => setTab("diagnostics")}
        >
          <Shield size={14} /> Advanced Governance Labs (17)
        </button>
      </div>

      {tab === "settings" && <SettingsView onAuthChange={onAuthChange} />}

      {tab === "local-ai" && (
        <div className="card" style={{ padding: 20, display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
            <div>
              <h2 style={{ margin: 0, fontSize: 18 }}>Local AI Bridge &amp; $0 Ollama Model Router</h2>
              <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--text-secondary)" }}>
                Connects ENVIOR directly to your local Ollama models (<code>qwen3:8b</code>, <code>qwen2.5-coder:14b</code>, <code>qwen2.5:3b</code>), local Git, Ruff, and Pytest for zero-cost autonomous engineering.
              </p>
            </div>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => void probeBridge()} disabled={checkingBridge}>
              <RefreshCw size={13} /> {checkingBridge ? "Checking..." : "Check Local Bridge"}
            </button>
          </div>

          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>Bridge URL:</span>
            <input
              value={bridgeUrl}
              onChange={(e) => setBridgeUrl(e.target.value)}
              style={{ width: 240, padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border)", fontSize: 12.5 }}
            />
          </div>

          {bridgeErr && (
            <div style={{ padding: 12, borderRadius: 8, border: "1px solid var(--amber)", background: "rgba(245,158,11,0.08)", fontSize: 13 }}>
              {bridgeErr}
            </div>
          )}

          {bridgeHealth && (
            <div className="grid-2">
              <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border)" }}>
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Bridge &amp; Ollama Status</div>
                <div style={{ fontSize: 16, fontWeight: 700, marginTop: 4, color: bridgeHealth.ollama_reachable ? "var(--emerald)" : "var(--amber)" }}>
                  {bridgeHealth.ollama_reachable ? "ONLINE — $0 Local AI Active" : "Bridge Online (Start Ollama to enable local AI)"}
                </div>
                <div style={{ marginTop: 8, fontSize: 12.5 }}>
                  <strong>Installed Local Models:</strong>{" "}
                  {bridgeHealth.ollama_models.length > 0 ? bridgeHealth.ollama_models.join(", ") : "None detected"}
                </div>
              </div>
              <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border)" }}>
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Registered Local Repositories</div>
                <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 12.5 }}>
                  {Object.entries(bridgeHealth.repos).map(([slug, path]) => (
                    <li key={slug}>
                      <strong>{slug}</strong>: <code>{path}</code>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "observability" && <ObservabilityView environments={environments} auditEvents={auditEvents} />}

      {tab === "diagnostics" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div className="card" style={{ padding: 12, display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
            <span style={{ fontSize: 12, fontWeight: 700, color: "var(--text-secondary)", marginRight: 6 }}>
              Governance &amp; Audit Lab:
            </span>
            {DIAGNOSTIC_PANELS.map((p) => (
              <button
                key={p.id}
                type="button"
                className={`btn btn-sm ${diagId === p.id ? "btn-primary" : ""}`}
                onClick={() => setDiagId(p.id)}
              >
                {p.label}
              </button>
            ))}
          </div>

          {diagId === "evolution-timeline" && <EvolutionTimelineView events={auditEvents} />}
          {diagId === "stabilization-center" && <StabilizationCenterView />}
          {diagId === "production-certification" && <ProductionCertificationView />}
          {diagId === "security-correctness" && <SecurityCorrectnessView />}
          {diagId === "ai-safety-reliability" && <AiSafetyReliabilityView />}
          {diagId === "evidence-over-optimism" && <EvidenceOverOptimismView />}
          {diagId === "database-changes" && <DatabaseChangesView />}
          {diagId === "platform-architecture" && <PlatformArchitectureView />}
          {diagId === "modular-monolith" && <ModularMonolithView />}
          {diagId === "integration-design" && <IntegrationDesignView />}
          {diagId === "preserve-before-replacing" && <PreserveBeforeReplacingView />}
          {diagId === "repo-truth" && <RepoTruthView />}
          {diagId === "tenant-ownership" && <TenantOwnershipView />}
          {diagId === "intelligence-command" && <IntelligenceCommandCenterView />}
          {diagId === "resource-network" && <ResourceNetworkView />}
          {diagId === "donation-inventory-rules" && <DonationInventoryRulesView />}
          {diagId === "movingon-lifecycle" && <MovingOnLifecycleView />}
        </div>
      )}
    </div>
  );
}
