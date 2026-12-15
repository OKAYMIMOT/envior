import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  Clock,
  FileText,
  History,
  Layers,
  Play,
  Plus,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  createProjectBrief,
  extractBriefRequirements,
  fetchProjectBriefs,
  reviewBriefAssumption,
  triggerBriefAction,
  updateBriefRequirement,
  updateProjectBrief,
  type BriefActionKind,
  type BriefInputs,
  type ProjectBrief,
} from "../api/client";

const EMPTY_INPUTS: BriefInputs = {
  problem_and_outcome: "",
  intended_users: "",
  core_workflows: [],
  required_features: [],
  explicit_exclusions: [],
  existing_systems: [],
  technology_constraints: [],
  security_compliance: "",
  scale_performance: "",
  budget_and_hosting: "",
  milestones: [],
  success_criteria: [],
  attachments: [],
  freeform_notes: "",
};

function splitLines(raw: string): string[] {
  return raw
    .split(/\r?\n|,/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function ProjectBriefStudioView({
  activeProjectId,
  onNotify,
  onError,
}: {
  activeProjectId: string;
  onNotify: (msg: string) => void;
  onError: (msg: string) => void;
}) {
  const [briefs, setBriefs] = useState<ProjectBrief[]>([]);
  const [activeBrief, setActiveBrief] = useState<ProjectBrief | null>(null);
  const [newTitle, setNewTitle] = useState("");
  const [newProblem, setNewProblem] = useState("");
  const [saveState, setSaveState] = useState<"saved" | "saving" | "unsaved" | "error">("saved");
  const [showEnrichment, setShowEnrichment] = useState(false);
  const [showVersions, setShowVersions] = useState(false);
  const [freeformDraft, setFreeformDraft] = useState("");
  const [summaryDraft, setSummaryDraft] = useState("");
  const [busy, setBusy] = useState(false);

  const loadBriefs = async () => {
    try {
      const res = await fetchProjectBriefs(activeProjectId || undefined);
      setBriefs(res.items);
      if (res.items.length > 0 && !activeBrief) {
        setActiveBrief(res.items[0]);
        setFreeformDraft(res.items[0].inputs.freeform_notes);
        setSummaryDraft(res.items[0].project_summary);
      }
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Failed to load project briefs");
    }
  };

  useEffect(() => {
    loadBriefs();
  }, [activeProjectId]);

  const syncBrief = (updated: ProjectBrief) => {
    setActiveBrief(updated);
    setFreeformDraft(updated.inputs.freeform_notes);
    setSummaryDraft(updated.project_summary);
    setBriefs((prev) => {
      const exists = prev.some((b) => b.id === updated.id);
      return exists ? prev.map((b) => (b.id === updated.id ? updated : b)) : [updated, ...prev];
    });
  };

  const handleCreateBrief = async (ev: React.FormEvent) => {
    ev.preventDefault();
    if (!newTitle.trim()) return;
    setBusy(true);
    try {
      const created = await createProjectBrief({
        title: newTitle.trim(),
        project_id: activeProjectId || null,
        inputs: {
          ...EMPTY_INPUTS,
          problem_and_outcome: newProblem.trim(),
        },
      });
      setNewTitle("");
      setNewProblem("");
      syncBrief(created);
      setSaveState("saved");
      onNotify(`Created project brief '${created.title}' (v${created.version}).`);
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Failed to create project brief");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveDraft = async (
    nextInputs: BriefInputs,
    changeSummary: string,
    nextSummary?: string
  ) => {
    if (!activeBrief) return;
    setSaveState("saving");
    try {
      const updated = await updateProjectBrief(activeBrief.id, {
        inputs: nextInputs,
        project_summary: nextSummary,
        change_summary: changeSummary,
      });
      syncBrief(updated);
      setSaveState("saved");
    } catch (e: unknown) {
      setSaveState("error");
      onError(e instanceof Error ? e.message : "Draft auto-save failed");
    }
  };

  const handleExtract = async () => {
    if (!activeBrief || !freeformDraft.trim()) return;
    setBusy(true);
    try {
      const updated = await extractBriefRequirements(activeBrief.id, freeformDraft);
      syncBrief(updated);
      onNotify("Extracted proposed requirements and inferred assumptions for review.");
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Requirement extraction failed");
    } finally {
      setBusy(false);
    }
  };

  const handleReviewAssumption = async (
    assumptionId: string,
    action: "accepted" | "rejected"
  ) => {
    if (!activeBrief) return;
    try {
      const updated = await reviewBriefAssumption(activeBrief.id, assumptionId, action);
      syncBrief(updated);
      onNotify(`Assumption marked ${action}.`);
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Failed to update assumption");
    }
  };

  const handleRequirementStatus = async (
    reqId: string,
    status: "accepted" | "rejected"
  ) => {
    if (!activeBrief) return;
    try {
      await updateBriefRequirement(activeBrief.id, reqId, { status });
      const res = await fetchProjectBriefs(activeProjectId || undefined);
      const refreshed = res.items.find((b) => b.id === activeBrief.id);
      if (refreshed) syncBrief(refreshed);
      onNotify(`Requirement ${reqId} marked ${status}.`);
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : "Failed to update requirement");
    }
  };

  const handleTriggerAction = async (action: BriefActionKind) => {
    if (!activeBrief) return;
    setBusy(true);
    try {
      const res = await triggerBriefAction(activeBrief.id, action);
      const list = await fetchProjectBriefs(activeProjectId || undefined);
      const refreshed = list.items.find((b) => b.id === activeBrief.id);
      if (refreshed) syncBrief(refreshed);
      onNotify(`Triggered '${res.action}' on brief v${res.version}.`);
    } catch (e: unknown) {
      onError(e instanceof Error ? e.message : `Cannot trigger ${action}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 10,
        }}
      >
        <div>
          <h2 style={{ margin: 0, fontSize: 18 }}>Project Brief Studio</h2>
          <p style={{ margin: "4px 0 0", color: "var(--text-secondary)", fontSize: 12.5 }}>
            Capture intent progressively, review extracted requirements and inferred assumptions,
            and unlock Research, Blueprint, and Build only when prerequisites pass.
          </p>
        </div>
        {activeBrief && (
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <span
              className={`badge ${
                saveState === "saved"
                  ? "badge-emerald"
                  : saveState === "error"
                    ? "badge-rose"
                    : "badge-amber"
              }`}
              role="status"
            >
              <Clock size={11} style={{ marginRight: 4 }} />
              {saveState === "saved"
                ? `Saved · v${activeBrief.version}`
                : saveState === "saving"
                  ? "Saving draft..."
                  : saveState === "error"
                    ? "Save error"
                    : "Unsaved changes"}
            </span>
            <button
              className="btn btn-sm"
              onClick={() => setShowVersions((prev) => !prev)}
            >
              <History size={13} /> History ({activeBrief.versions.length})
            </button>
          </div>
        )}
      </div>

      {/* Create New Brief Draft */}
      <div className="card">
        <strong style={{ fontSize: 13, display: "block", marginBottom: 10 }}>
          Start a Guided Project Brief (Required Core Only)
        </strong>
        <form
          onSubmit={handleCreateBrief}
          style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}
        >
          <input
            className="input"
            placeholder="Brief title (e.g. Incident Triage Copilot)"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            required
          />
          <input
            className="input"
            style={{ flex: 1, minWidth: 260 }}
            placeholder="Problem & intended outcome (required to begin)"
            value={newProblem}
            onChange={(e) => setNewProblem(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={busy}>
            <Plus size={14} /> New Brief Draft
          </button>
        </form>
        {briefs.length > 0 && (
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 10 }}>
            {briefs.map((b) => (
              <button
                key={b.id}
                className={`btn btn-sm ${activeBrief?.id === b.id ? "btn-primary" : ""}`}
                onClick={() => syncBrief(b)}
              >
                <FileText size={12} /> {b.title} (v{b.version})
              </button>
            ))}
          </div>
        )}
      </div>

      {activeBrief && (
        <>
          {/* Prerequisite-Gated Action Bar */}
          <div
            className="card"
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              flexWrap: "wrap",
              gap: 12,
            }}
          >
            <div>
              <strong style={{ fontSize: 13.5 }}>Lifecycle Actions (Prerequisite-Gated)</strong>
              <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                Actions unlock only when required inputs, accepted requirements, and contradiction checks pass.
              </div>
            </div>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {activeBrief.action_readiness.map((ar) => {
                const reasonText = [...ar.missing_prerequisites, ...ar.blocking_diagnostics].join("; ");
                return (
                  <button
                    key={ar.action}
                    className={`btn btn-sm ${ar.ready ? "btn-primary" : ""}`}
                    disabled={!ar.ready || busy}
                    title={ar.ready ? `Run ${ar.label}` : `Blocked: ${reasonText}`}
                    onClick={() => handleTriggerAction(ar.action)}
                  >
                    {ar.action === "research" ? (
                      <Search size={13} />
                    ) : ar.action === "create_blueprint" ? (
                      <Layers size={13} />
                    ) : (
                      <Play size={13} />
                    )}
                    {ar.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="grid-2">
            {/* Left Column: Progressive Inputs & Free-Form Extraction */}
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div className="card">
                <strong style={{ fontSize: 13.5, display: "block", marginBottom: 8 }}>
                  1. Core Problem & Outcome (Required)
                </strong>
                <textarea
                  className="input"
                  rows={3}
                  style={{ width: "100%", resize: "vertical" }}
                  value={activeBrief.inputs.problem_and_outcome}
                  onChange={(e) => {
                    const next = { ...activeBrief.inputs, problem_and_outcome: e.target.value };
                    setActiveBrief({ ...activeBrief, inputs: next });
                    setSaveState("unsaved");
                  }}
                  onBlur={() =>
                    handleSaveDraft(activeBrief.inputs, "Updated problem and intended outcome")
                  }
                  placeholder="Describe the problem and measurable outcome..."
                />

                <div style={{ marginTop: 12, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
                    Optional Enrichment (Users, Scope, Constraints, Success Criteria)
                  </strong>
                  <button
                    className="btn btn-sm"
                    onClick={() => setShowEnrichment((prev) => !prev)}
                  >
                    {showEnrichment ? "Hide Optional Fields" : "Expand Enrichment"}
                  </button>
                </div>

                {showEnrichment && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 10 }}>
                    <input
                      className="input"
                      placeholder="Intended users & operating context"
                      value={activeBrief.inputs.intended_users}
                      onChange={(e) => {
                        const next = { ...activeBrief.inputs, intended_users: e.target.value };
                        setActiveBrief({ ...activeBrief, inputs: next });
                        setSaveState("unsaved");
                      }}
                      onBlur={() => handleSaveDraft(activeBrief.inputs, "Updated intended users")}
                    />
                    <input
                      className="input"
                      placeholder="Required features (comma-separated)"
                      defaultValue={activeBrief.inputs.required_features.join(", ")}
                      onBlur={(e) => {
                        const next = {
                          ...activeBrief.inputs,
                          required_features: splitLines(e.target.value),
                        };
                        handleSaveDraft(next, "Updated required features");
                      }}
                    />
                    <input
                      className="input"
                      placeholder="Explicit exclusions (comma-separated)"
                      defaultValue={activeBrief.inputs.explicit_exclusions.join(", ")}
                      onBlur={(e) => {
                        const next = {
                          ...activeBrief.inputs,
                          explicit_exclusions: splitLines(e.target.value),
                        };
                        handleSaveDraft(next, "Updated explicit exclusions");
                      }}
                    />
                    <input
                      className="input"
                      placeholder="Security, privacy, compliance & data residency"
                      value={activeBrief.inputs.security_compliance}
                      onChange={(e) => {
                        const next = { ...activeBrief.inputs, security_compliance: e.target.value };
                        setActiveBrief({ ...activeBrief, inputs: next });
                        setSaveState("unsaved");
                      }}
                      onBlur={() =>
                        handleSaveDraft(activeBrief.inputs, "Updated security and compliance")
                      }
                    />
                    <input
                      className="input"
                      placeholder="Success criteria (comma-separated)"
                      defaultValue={activeBrief.inputs.success_criteria.join(", ")}
                      onBlur={(e) => {
                        const next = {
                          ...activeBrief.inputs,
                          success_criteria: splitLines(e.target.value),
                        };
                        handleSaveDraft(next, "Updated success criteria");
                      }}
                    />
                  </div>
                )}
              </div>

              {/* Free-Form Extraction */}
              <div className="card">
                <strong style={{ fontSize: 13.5, display: "block", marginBottom: 6 }}>
                  2. Free-Form Intake → Proposed Requirements
                </strong>
                <p style={{ fontSize: 12, color: "var(--text-secondary)", margin: "0 0 8px" }}>
                  Paste notes or bullet points. Extracted items are marked <code>proposed</code> until you accept them.
                </p>
                <textarea
                  className="input"
                  rows={3}
                  style={{ width: "100%", resize: "vertical" }}
                  value={freeformDraft}
                  onChange={(e) => setFreeformDraft(e.target.value)}
                  placeholder="e.g. Must authenticate users via SSO. Should export audit logs to CSV. Integrate with Slack webhooks."
                />
                <div style={{ marginTop: 8, display: "flex", justifyContent: "flex-end" }}>
                  <button
                    className="btn btn-primary btn-sm"
                    disabled={busy || !freeformDraft.trim()}
                    onClick={handleExtract}
                  >
                    <Sparkles size={13} /> Extract Proposed Requirements
                  </button>
                </div>
              </div>

              {/* Editable Project Summary */}
              <div className="card">
                <strong style={{ fontSize: 13.5, display: "block", marginBottom: 6 }}>
                  3. Editable Project Summary
                </strong>
                <textarea
                  className="input"
                  rows={3}
                  style={{ width: "100%", resize: "vertical" }}
                  value={summaryDraft}
                  onChange={(e) => {
                    setSummaryDraft(e.target.value);
                    setSaveState("unsaved");
                  }}
                />
                <div style={{ marginTop: 8, display: "flex", justifyContent: "flex-end" }}>
                  <button
                    className="btn btn-sm"
                    onClick={() =>
                      handleSaveDraft(activeBrief.inputs, "Edited project summary", summaryDraft)
                    }
                  >
                    Save Summary
                  </button>
                </div>
              </div>
            </div>

            {/* Right Column: Diagnostics, Inferred Assumptions, Requirements */}
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              {/* Diagnostics */}
              <div className="card">
                <strong style={{ fontSize: 13.5, display: "block", marginBottom: 8 }}>
                  Diagnostics — Ambiguities, Contradictions & Risks ({activeBrief.diagnostics.length})
                </strong>
                {activeBrief.diagnostics.length === 0 ? (
                  <div style={{ fontSize: 12.5, color: "var(--emerald)" }}>
                    No blocking contradictions or missing constraints detected.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {activeBrief.diagnostics.map((d) => (
                      <div
                        key={d.id}
                        style={{
                          padding: "8px 10px",
                          borderRadius: 8,
                          background: "var(--bg-elevated)",
                          border: "1px solid var(--border-subtle)",
                          fontSize: 12,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                          <strong>
                            <AlertTriangle size={12} style={{ marginRight: 4 }} />
                            {d.kind.replace("_", " ")}
                          </strong>
                          <span
                            className={`badge ${
                              d.severity === "blocking"
                                ? "badge-rose"
                                : d.severity === "warning"
                                  ? "badge-amber"
                                  : "badge-sky"
                            }`}
                          >
                            {d.severity}
                          </span>
                        </div>
                        <div style={{ marginTop: 4, color: "var(--text-primary)" }}>{d.message}</div>
                        {d.suggestion && (
                          <div style={{ marginTop: 3, color: "var(--text-secondary)" }}>
                            Suggestion: {d.suggestion}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Inferred Assumptions */}
              <div className="card">
                <strong style={{ fontSize: 13.5, display: "block", marginBottom: 8 }}>
                  Inferred Assumptions ({activeBrief.assumptions.length})
                </strong>
                {activeBrief.assumptions.length === 0 ? (
                  <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                    No inferred assumptions yet. Extract from free-form notes to surface assumptions.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {activeBrief.assumptions.map((a) => (
                      <div
                        key={a.id}
                        style={{
                          padding: "8px 10px",
                          borderRadius: 8,
                          background: "var(--bg-elevated)",
                          border: "1px solid var(--border-subtle)",
                          fontSize: 12,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                          <span style={{ color: "var(--text-primary)" }}>{a.statement}</span>
                          <span
                            className={`badge ${
                              a.status === "accepted" || a.status === "edited"
                                ? "badge-emerald"
                                : a.status === "rejected"
                                  ? "badge-rose"
                                  : "badge-amber"
                            }`}
                          >
                            {a.status}
                          </span>
                        </div>
                        <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                          {a.rationale}
                        </div>
                        {a.status === "inferred" && (
                          <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
                            <button
                              className="btn btn-sm btn-primary"
                              onClick={() => handleReviewAssumption(a.id, "accepted")}
                            >
                              <Check size={12} /> Accept
                            </button>
                            <button
                              className="btn btn-sm"
                              onClick={() => handleReviewAssumption(a.id, "rejected")}
                            >
                              <X size={12} /> Reject
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Structured Requirements */}
              <div className="card">
                <strong style={{ fontSize: 13.5, display: "block", marginBottom: 8 }}>
                  Structured Requirements ({activeBrief.requirements.length})
                </strong>
                {activeBrief.requirements.length === 0 ? (
                  <div style={{ fontSize: 12.5, color: "var(--text-muted)" }}>
                    No requirements yet. Use Free-Form Intake above to propose structured requirements.
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                    {activeBrief.requirements.map((r) => (
                      <div
                        key={r.id}
                        style={{
                          padding: "8px 10px",
                          borderRadius: 8,
                          background: "var(--bg-elevated)",
                          border: "1px solid var(--border-subtle)",
                          fontSize: 12,
                        }}
                      >
                        <div style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>
                          <div>
                            <code style={{ fontSize: 11, color: "var(--text-muted)" }}>{r.id}</code>{" "}
                            <span style={{ color: "var(--text-primary)" }}>{r.description}</span>
                          </div>
                          <span
                            className={`badge ${
                              r.status === "verified" || r.status === "accepted"
                                ? "badge-emerald"
                                : r.status === "rejected" || r.status === "blocked"
                                  ? "badge-rose"
                                  : "badge-amber"
                            }`}
                          >
                            {r.status}
                          </span>
                        </div>
                        <div style={{ marginTop: 4, color: "var(--text-secondary)", fontSize: 11.5 }}>
                          Category: <strong>{r.category}</strong> · Priority: <strong>{r.priority}</strong>{" "}
                          · Evidence: <strong>{r.evidence_links.length}</strong>
                        </div>
                        {r.status === "proposed" && (
                          <div style={{ display: "flex", gap: 6, marginTop: 8 }}>
                            <button
                              className="btn btn-sm btn-primary"
                              onClick={() => handleRequirementStatus(r.id, "accepted")}
                            >
                              <Check size={12} /> Accept
                            </button>
                            <button
                              className="btn btn-sm"
                              onClick={() => handleRequirementStatus(r.id, "rejected")}
                            >
                              <X size={12} /> Reject
                            </button>
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>

          {showVersions && (
            <div className="card">
              <strong style={{ fontSize: 13.5, display: "block", marginBottom: 8 }}>
                Draft Version History ({activeBrief.versions.length})
              </strong>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {activeBrief.versions
                  .slice()
                  .reverse()
                  .map((v) => (
                    <div
                      key={v.version}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        fontSize: 12,
                        padding: "6px 8px",
                        borderRadius: 6,
                        background: "var(--bg-elevated)",
                      }}
                    >
                      <span>
                        <strong>v{v.version}</strong> — {v.change_summary}
                      </span>
                      <code style={{ color: "var(--text-muted)" }}>{v.saved_at}</code>
                    </div>
                  ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
