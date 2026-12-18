import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Users,
  XCircle,
} from "lucide-react";
import { API_BASE } from "../api/client";

type WorkspaceRole = "admin" | "operations_staff" | "volunteer" | "external_partner";

interface QueueItem {
  id: string;
  type: string;
  title: string;
  priority: string;
  overdue: boolean;
}

interface AIRecommendation {
  recommendation_id: string;
  task_type: string;
  decision_type: string;
  summary: string;
  confidence: number;
  approval_status: string;
  requires_human_approval: boolean;
  provenance: {
    provider_mode: string;
    model_id: string;
    deterministic_fallback: boolean;
  };
}

interface AccessibilityCheck {
  id: string;
  name: string;
  status: string;
}

interface CommandCenterSnapshot {
  org_id: string;
  role: WorkspaceRole;
  kpis: {
    actionable_queue_count: number;
    overdue_tasks: number;
    pending_ai_approvals: number;
    integration_health: string;
    movingon_webhook_lag_ms: number;
    households_served_30d: number;
  };
  queues: QueueItem[];
  pending_recommendations: AIRecommendation[];
  accessibility_audit: {
    standard: string;
    checks: AccessibilityCheck[];
    supported_browsers: string[];
    overall_status: string;
  };
  generated_at: string;
}

const ROLES: { id: WorkspaceRole; label: string }[] = [
  { id: "admin", label: "Admin" },
  { id: "operations_staff", label: "Operations Staff" },
  { id: "volunteer", label: "Volunteer" },
  { id: "external_partner", label: "External Partner" },
];

const ENDPOINT_BASE = `${API_BASE}/api/v1/intelligence-ux`;

export function IntelligenceCommandCenterView() {
  const [role, setRole] = useState<WorkspaceRole>("operations_staff");
  const [snapshot, setSnapshot] = useState<CommandCenterSnapshot | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // AI Workbench state
  const [donationText, setDonationText] = useState(
    "12 winter coats and 5 warm blankets from fictional estate donor"
  );
  const [qaQuestion, setQaQuestion] = useState("Can AI automatically approve a donation?");
  const [aiResult, setAiResult] = useState<string | null>(null);
  const [aiBusy, setAiBusy] = useState(false);

  const loadSnapshot = useCallback(async (activeRole: WorkspaceRole) => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(
        `${ENDPOINT_BASE}/command-center?org_id=org-harborlight-pilot&role=${encodeURIComponent(activeRole)}`
      );
      if (!res.ok) {
        throw new Error(`Command center request failed (${res.status})`);
      }
      const data: CommandCenterSnapshot = await res.json();
      setSnapshot(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load command center");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSnapshot(role);
  }, [role, loadSnapshot]);

  async function handleClassifyDonation(e: React.FormEvent) {
    e.preventDefault();
    if (!donationText.trim()) return;
    setAiBusy(true);
    setError(null);
    try {
      const res = await fetch(`${ENDPOINT_BASE}/classify-donation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          org_id: "org-harborlight-pilot",
          description: donationText,
          donor_name: "Fictional Donor",
        }),
      });
      if (!res.ok) throw new Error(`Classification failed (${res.status})`);
      const rec = await res.json();
      setAiResult(
        `Classified as "${rec.payload?.category}" (confidence ${Math.round(
          (rec.confidence ?? 0) * 100
        )}%) — queued for human approval (${rec.recommendation_id}).`
      );
      await loadSnapshot(role);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Classification failed");
    } finally {
      setAiBusy(false);
    }
  }

  async function handleStaffQA(e: React.FormEvent) {
    e.preventDefault();
    if (!qaQuestion.trim()) return;
    setAiBusy(true);
    setError(null);
    try {
      const res = await fetch(`${ENDPOINT_BASE}/staff-qa`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          org_id: "org-harborlight-pilot",
          question: qaQuestion,
        }),
      });
      if (!res.ok) throw new Error(`Staff Q&A failed (${res.status})`);
      const data = await res.json();
      setAiResult(`${data.answer} [Source: ${data.citation}]`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Staff Q&A failed");
    } finally {
      setAiBusy(false);
    }
  }

  async function handleHumanDecision(recId: string, decision: "APPROVED" | "REJECTED") {
    setError(null);
    try {
      const res = await fetch(`${ENDPOINT_BASE}/recommendations/${recId}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          actor: `staff:${role}`,
          decision,
          rationale: `Reviewed in Operational Command Center by ${role}`,
        }),
      });
      if (!res.ok) throw new Error(`Decision failed (${res.status})`);
      await loadSnapshot(role);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record decision");
    }
  }

  return (
    <section
      aria-label="Harborlight Intelligence and Operational Command Center"
      className="space-y-6 p-4 md:p-6"
    >
      {/* Header & Role Switcher */}
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-amber-500" aria-hidden="true" />
            Intelligence &amp; Operational Command Center
          </h1>
          <p className="text-sm opacity-75">
            Phase 6 (PR 1.6) — Provider-independent AI assistance with mandatory human approval,
            role-aware queues, and WCAG 2.1 AA accessibility.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div
            role="tablist"
            aria-label="Workspace role selector"
            className="inline-flex rounded-lg border border-neutral-700/40 p-1 gap-1"
          >
            {ROLES.map((r) => {
              const active = role === r.id;
              return (
                <button
                  key={r.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setRole(r.id)}
                  className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500 ${
                    active
                      ? "bg-amber-600 text-white"
                      : "hover:bg-neutral-500/15 opacity-80"
                  }`}
                >
                  {r.label}
                </button>
              );
            })}
          </div>
          <button
            type="button"
            onClick={() => void loadSnapshot(role)}
            aria-label="Refresh command center"
            className="inline-flex items-center gap-1.5 rounded-md border border-neutral-700/40 px-3 py-1.5 text-xs font-medium hover:bg-neutral-500/10 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} aria-hidden="true" />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-400 flex items-center gap-2"
        >
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error}</span>
        </div>
      )}

      {/* KPI Strip */}
      {snapshot && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <div className="rounded-xl border border-neutral-700/30 p-4">
            <div className="text-xs uppercase tracking-wider opacity-70">Actionable Queue</div>
            <div className="mt-1 text-2xl font-bold">{snapshot.kpis.actionable_queue_count}</div>
            <div className="text-xs opacity-65 mt-1">
              {snapshot.kpis.overdue_tasks} overdue task(s)
            </div>
          </div>
          <div className="rounded-xl border border-neutral-700/30 p-4">
            <div className="text-xs uppercase tracking-wider opacity-70">Pending AI Approvals</div>
            <div className="mt-1 text-2xl font-bold">{snapshot.kpis.pending_ai_approvals}</div>
            <div className="text-xs opacity-65 mt-1">Human-in-the-loop required</div>
          </div>
          <div className="rounded-xl border border-neutral-700/30 p-4">
            <div className="text-xs uppercase tracking-wider opacity-70">Integration Health</div>
            <div className="mt-1 text-2xl font-bold capitalize">
              {snapshot.kpis.integration_health}
            </div>
            <div className="text-xs opacity-65 mt-1">
              MovingOn lag: {snapshot.kpis.movingon_webhook_lag_ms} ms
            </div>
          </div>
          <div className="rounded-xl border border-neutral-700/30 p-4">
            <div className="text-xs uppercase tracking-wider opacity-70">Households Served (30d)</div>
            <div className="mt-1 text-2xl font-bold">{snapshot.kpis.households_served_30d}</div>
            <div className="text-xs opacity-65 mt-1">Role: {snapshot.role}</div>
          </div>
        </div>
      )}

      {/* Main 2-Column Operational Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Role-Aware Queue */}
        <div className="rounded-xl border border-neutral-700/30 p-5 space-y-4">
          <h2 className="text-sm font-semibold uppercase tracking-wider flex items-center gap-2">
            <Users className="h-4 w-4 text-amber-500" aria-hidden="true" />
            Role-Aware Operational Queue
          </h2>
          {!snapshot || snapshot.queues.length === 0 ? (
            <p className="text-sm opacity-70">No active queue items for this role.</p>
          ) : (
            <ul className="space-y-2.5">
              {snapshot.queues.map((item) => (
                <li
                  key={item.id}
                  className="rounded-lg border border-neutral-700/30 p-3 flex items-center justify-between gap-3"
                >
                  <div>
                    <div className="text-sm font-medium">{item.title}</div>
                    <div className="text-xs opacity-65 mt-0.5">
                      Type: {item.type.replace("_", " ")} · Priority: {item.priority}
                    </div>
                  </div>
                  {item.overdue && (
                    <span className="shrink-0 rounded-full bg-red-500/15 text-red-400 px-2.5 py-0.5 text-xs font-semibold">
                      Overdue
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* AI Intelligence Workbench */}
        <div className="rounded-xl border border-neutral-700/30 p-5 space-y-4">
          <h2 className="text-sm font-semibold uppercase tracking-wider flex items-center gap-2">
            <Bot className="h-4 w-4 text-amber-500" aria-hidden="true" />
            AI Intelligence Workbench (Deterministic Fallback Ready)
          </h2>

          <form onSubmit={handleClassifyDonation} className="space-y-2">
            <label htmlFor="hl-donation-desc" className="block text-xs font-medium opacity-80">
              Donation Classification &amp; Intake Triage
            </label>
            <div className="flex gap-2">
              <input
                id="hl-donation-desc"
                type="text"
                value={donationText}
                onChange={(e) => setDonationText(e.target.value)}
                className="flex-1 rounded-md border border-neutral-700/40 bg-transparent px-3 py-1.5 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500"
                placeholder="Describe donated items..."
              />
              <button
                type="submit"
                disabled={aiBusy}
                className="rounded-md bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500"
              >
                Classify
              </button>
            </div>
          </form>

          <form onSubmit={handleStaffQA} className="space-y-2">
            <label htmlFor="hl-staff-qa" className="block text-xs font-medium opacity-80">
              Staff Policy Q&amp;A
            </label>
            <div className="flex gap-2">
              <input
                id="hl-staff-qa"
                type="text"
                value={qaQuestion}
                onChange={(e) => setQaQuestion(e.target.value)}
                className="flex-1 rounded-md border border-neutral-700/40 bg-transparent px-3 py-1.5 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500"
                placeholder="Ask an operational policy question..."
              />
              <button
                type="submit"
                disabled={aiBusy}
                className="rounded-md border border-neutral-700/40 px-3 py-1.5 text-xs font-semibold hover:bg-neutral-500/15 disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-500"
              >
                Ask AI
              </button>
            </div>
          </form>

          <div
            aria-live="polite"
            className="rounded-lg border border-neutral-700/30 bg-neutral-500/5 p-3 text-xs min-h-[48px]"
          >
            {aiResult ?? "Run a classification or staff Q&A query to inspect AI provenance."}
          </div>
        </div>
      </div>

      {/* Human-in-the-Loop Approval Queue & Accessibility Audit */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="rounded-xl border border-neutral-700/30 p-5 space-y-4">
          <h2 className="text-sm font-semibold uppercase tracking-wider flex items-center gap-2">
            <ClipboardCheck className="h-4 w-4 text-amber-500" aria-hidden="true" />
            Human-in-the-Loop Approval Queue
          </h2>
          {!snapshot || snapshot.pending_recommendations.length === 0 ? (
            <p className="text-sm opacity-70">
              No pending AI recommendations requiring human sign-off for this role.
            </p>
          ) : (
            <ul className="space-y-3">
              {snapshot.pending_recommendations.map((rec) => (
                <li
                  key={rec.recommendation_id}
                  className="rounded-lg border border-neutral-700/30 p-3 space-y-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-sm font-medium">{rec.summary}</div>
                      <div className="text-xs opacity-65">
                        {rec.task_type} · Confidence {Math.round(rec.confidence * 100)}% · Model:{" "}
                        {rec.provenance.model_id}
                      </div>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => void handleHumanDecision(rec.recommendation_id, "APPROVED")}
                      className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      Approve
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleHumanDecision(rec.recommendation_id, "REJECTED")}
                      className="inline-flex items-center gap-1 rounded-md bg-red-600/80 px-2.5 py-1 text-xs font-semibold text-white hover:bg-red-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-400"
                    >
                      <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                      Reject
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* Accessibility & Browser Compatibility */}
        <div className="rounded-xl border border-neutral-700/30 p-5 space-y-4">
          <h2 className="text-sm font-semibold uppercase tracking-wider flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emerald-500" aria-hidden="true" />
            Accessibility &amp; Browser Compatibility (PR 34)
          </h2>
          {snapshot && (
            <>
              <ul className="space-y-2">
                {snapshot.accessibility_audit.checks.map((chk) => (
                  <li
                    key={chk.id}
                    className="flex items-center justify-between text-xs border-b border-neutral-700/20 pb-1.5"
                  >
                    <span>{chk.name}</span>
                    <span className="rounded-full bg-emerald-500/15 text-emerald-400 px-2 py-0.5 font-semibold uppercase">
                      {chk.status}
                    </span>
                  </li>
                ))}
              </ul>
              <div className="text-xs opacity-70">
                Supported browsers: {snapshot.accessibility_audit.supported_browsers.join(", ")}
              </div>
            </>
          )}
        </div>
      </div>
    </section>
  );
}
