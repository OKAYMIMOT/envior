import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Clock,
  ExternalLink,
  Filter,
  GitCommit,
  History,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldAlert,
} from "lucide-react";
import {
  fetchProjectHistory,
  fetchProjectRollbackPreview,
  type ExperienceMode,
  type HistoryEventCategory,
  type HistoryRollbackPreview,
  type ProjectHistoryEvent,
  type ProjectHistorySummary,
} from "../api/client";

const CATEGORY_META: Record<
  HistoryEventCategory,
  { label: string; color: string }
> = {
  brief_requirement: { label: "Brief & Requirements", color: "var(--sky)" },
  blueprint_revision: { label: "Blueprint Revisions", color: "var(--accent)" },
  capability_selection: { label: "Capability Selections", color: "var(--emerald)" },
  agent_execution: { label: "Agent Runs", color: "var(--sky)" },
  code_commit: { label: "Code & Commits", color: "var(--text-primary)" },
  verification_test: { label: "Tests & Verification", color: "var(--emerald)" },
  deployment_rollback: { label: "Deployments & Rollbacks", color: "var(--amber)" },
  approval_decision: { label: "Approvals & Decisions", color: "var(--amber)" },
  learning_evaluation: { label: "Learning & Eval", color: "var(--sky)" },
};

const ALL_CATEGORIES = Object.keys(CATEGORY_META) as HistoryEventCategory[];

export interface ProjectHistoryViewProps {
  projectId: string;
  mode?: ExperienceMode;
}

export function ProjectHistoryView({
  projectId,
  mode = "builder",
}: ProjectHistoryViewProps) {
  const [summary, setSummary] = useState<ProjectHistorySummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedCategories, setSelectedCategories] = useState<HistoryEventCategory[]>([]);
  const [selectedActor, setSelectedActor] = useState<string>("");
  const [selectedVersion, setSelectedVersion] = useState<string>("");
  const [search, setSearch] = useState<string>("");
  const [reversibleOnly, setReversibleOnly] = useState(false);
  const [order, setOrder] = useState<"desc" | "asc">("desc");
  const [selectedEvent, setSelectedEvent] = useState<ProjectHistoryEvent | null>(null);
  const [rollbackPreview, setRollbackPreview] = useState<HistoryRollbackPreview | null>(null);
  const [rollbackError, setRollbackError] = useState<string | null>(null);

  const loadHistory = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchProjectHistory(projectId, {
        mode,
        categories: selectedCategories.length > 0 ? selectedCategories : undefined,
        actor: selectedActor || undefined,
        project_version: selectedVersion ? Number(selectedVersion) : undefined,
        search: search.trim() || undefined,
        reversible_only: reversibleOnly,
        order,
      });
      setSummary(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load project history.");
    } finally {
      setLoading(false);
    }
  }, [projectId, mode, selectedCategories, selectedActor, selectedVersion, search, reversibleOnly, order]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  const toggleCategory = (cat: HistoryEventCategory) => {
    setSelectedCategories((prev) =>
      prev.includes(cat) ? prev.filter((item) => item !== cat) : [...prev, cat]
    );
  };

  const handleRollbackPreview = async (targetVersion: number) => {
    setRollbackError(null);
    try {
      const preview = await fetchProjectRollbackPreview(projectId, targetVersion);
      setRollbackPreview(preview);
    } catch (err) {
      setRollbackError(
        err instanceof Error ? err.message : "Unable to compute rollback preview."
      );
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div
        className="card"
        style={{
          padding: 18,
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 12,
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <History size={18} />
            <h2 style={{ margin: 0, fontSize: 16 }}>
              Project History {summary ? `— ${summary.project_name}` : ""}
            </h2>
          </div>
          <div
            style={{
              marginTop: 4,
              fontSize: 12,
              color: "var(--text-muted)",
              fontFamily: "var(--font-mono, monospace)",
            }}
          >
            project={projectId} · mode={mode}
            {summary
              ? ` · events=${summary.filtered_events}/${summary.total_events} · latest=v${summary.latest_project_version}`
              : ""}
          </div>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {summary && (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "4px 10px",
                borderRadius: 999,
                fontSize: 11.5,
                fontWeight: 600,
                background: summary.hash_chain_verified
                  ? "rgba(16, 185, 129, 0.14)"
                  : "rgba(244, 63, 94, 0.14)",
                color: summary.hash_chain_verified ? "var(--emerald)" : "var(--rose)",
              }}
            >
              {summary.hash_chain_verified ? (
                <CheckCircle2 size={13} />
              ) : (
                <ShieldAlert size={13} />
              )}
              {summary.hash_chain_verified ? "Hash Chain Verified" : "Chain Unverified"}
            </span>
          )}

          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setOrder((prev) => (prev === "desc" ? "asc" : "desc"))}
          >
            <Clock size={14} />
            {order === "desc" ? "Newest first" : "Oldest first"}
          </button>

          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void loadHistory()}
            disabled={loading}
          >
            <RefreshCw size={14} />
            Refresh
          </button>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="card" style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flex: "1 1 220px" }}>
            <Search size={14} style={{ color: "var(--text-muted)" }} />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search titles, summaries, actors, object IDs, or evidence..."
              aria-label="Search project history"
              style={{
                width: "100%",
                padding: "6px 10px",
                borderRadius: 8,
                border: "1px solid var(--border-subtle)",
                background: "var(--bg-elevated)",
                color: "var(--text-primary)",
                fontSize: 12.5,
              }}
            />
          </div>

          <select
            aria-label="Filter by actor"
            value={selectedActor}
            onChange={(e) => setSelectedActor(e.target.value)}
            style={{
              padding: "6px 10px",
              borderRadius: 8,
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              fontSize: 12.5,
            }}
          >
            <option value="">All actors</option>
            {(summary?.actors ?? []).map((actor) => (
              <option key={actor} value={actor}>
                {actor}
              </option>
            ))}
          </select>

          <select
            aria-label="Filter by project version"
            value={selectedVersion}
            onChange={(e) => setSelectedVersion(e.target.value)}
            style={{
              padding: "6px 10px",
              borderRadius: 8,
              border: "1px solid var(--border-subtle)",
              background: "var(--bg-elevated)",
              color: "var(--text-primary)",
              fontSize: 12.5,
            }}
          >
            <option value="">All versions</option>
            {(summary?.versions ?? []).map((v) => (
              <option key={v} value={String(v)}>
                v{v}
              </option>
            ))}
          </select>

          <label style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12.5 }}>
            <input
              type="checkbox"
              checked={reversibleOnly}
              onChange={(e) => setReversibleOnly(e.target.checked)}
            />
            Reversible checkpoints only
          </label>
        </div>

        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 6 }}>
          <Filter size={13} style={{ color: "var(--text-muted)" }} />
          {ALL_CATEGORIES.map((cat) => {
            const active = selectedCategories.includes(cat);
            const count = summary?.counts_by_category[cat] ?? 0;
            return (
              <button
                key={cat}
                type="button"
                onClick={() => toggleCategory(cat)}
                style={{
                  padding: "4px 10px",
                  borderRadius: 999,
                  fontSize: 11.5,
                  fontWeight: 600,
                  cursor: "pointer",
                  border: active
                    ? "1px solid var(--accent)"
                    : "1px solid var(--border-subtle)",
                  background: active ? "var(--accent)" : "var(--bg-elevated)",
                  color: active ? "#ffffff" : "var(--text-secondary)",
                }}
              >
                {CATEGORY_META[cat].label} ({count})
              </button>
            );
          })}
        </div>
      </div>

      {error && (
        <div
          className="card"
          style={{
            padding: 14,
            borderColor: "var(--rose)",
            color: "var(--rose)",
            fontSize: 13,
          }}
        >
          {error}
        </div>
      )}

      {rollbackError && (
        <div
          className="card"
          style={{
            padding: 12,
            borderColor: "var(--amber)",
            color: "var(--amber)",
            fontSize: 12.5,
          }}
        >
          {rollbackError}
        </div>
      )}

      {rollbackPreview && (
        <div
          className="card"
          style={{
            padding: 14,
            borderColor: rollbackPreview.supported ? "var(--amber)" : "var(--border-subtle)",
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <strong style={{ fontSize: 13 }}>
              Rollback Preview: v{rollbackPreview.current_version} -&gt; v
              {rollbackPreview.target_version}
            </strong>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setRollbackPreview(null)}
            >
              Dismiss
            </button>
          </div>
          <div style={{ fontSize: 12.5, color: "var(--text-secondary)" }}>
            {rollbackPreview.reason}
          </div>
          <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
            Affected subsequent events: {rollbackPreview.events_after_target.length} · Human
            approval required: {rollbackPreview.requires_human_approval ? "Yes" : "No"}
          </div>
        </div>
      )}

      {/* Chronological Timeline */}
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        {loading && !summary ? (
          <div className="card" style={{ padding: 20, fontSize: 13, color: "var(--text-muted)" }}>
            Loading project history...
          </div>
        ) : !summary || summary.events.length === 0 ? (
          <div className="card" style={{ padding: 24, fontSize: 13, color: "var(--text-secondary)" }}>
            No project history events match the current filters.
          </div>
        ) : (
          summary.events.map((ev) => {
            const meta = CATEGORY_META[ev.category];
            const isSelected = selectedEvent?.event_id === ev.event_id;
            return (
              <article
                key={ev.event_id}
                className="card"
                style={{
                  padding: "14px 16px",
                  borderColor: isSelected ? "var(--sky)" : "var(--border-subtle)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                }}
              >
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: 8,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                    <span
                      style={{
                        padding: "2px 9px",
                        borderRadius: 999,
                        fontSize: 11,
                        fontWeight: 600,
                        background: "var(--bg-elevated)",
                        color: meta.color,
                      }}
                    >
                      {meta.label}
                    </span>
                    <span
                      style={{
                        padding: "2px 8px",
                        borderRadius: 6,
                        fontSize: 11,
                        fontFamily: "var(--font-mono, monospace)",
                        background: "var(--bg-elevated)",
                        color: "var(--text-secondary)",
                      }}
                    >
                      v{ev.project_version}
                    </span>
                    <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                      {ev.actor} ({ev.actor_kind})
                    </span>
                  </div>
                  <time
                    style={{
                      fontSize: 11.5,
                      color: "var(--text-muted)",
                      fontFamily: "var(--font-mono, monospace)",
                    }}
                  >
                    {ev.timestamp}
                  </time>
                </div>

                <div>
                  <strong style={{ fontSize: 14 }}>{ev.title}</strong>
                  <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "var(--text-secondary)" }}>
                    {ev.summary}
                  </p>
                </div>

                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    flexWrap: "wrap",
                    gap: 8,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                    {ev.object_link.route_hash ? (
                      <a
                        href={ev.object_link.route_hash}
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 4,
                          fontSize: 12,
                          color: "var(--sky)",
                          textDecoration: "none",
                        }}
                      >
                        <ExternalLink size={12} />
                        {ev.object_link.label} ({ev.object_link.object_id})
                      </a>
                    ) : (
                      <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                        <GitCommit size={12} style={{ marginRight: 4, verticalAlign: "middle" }} />
                        {ev.object_link.label} ({ev.object_link.object_id})
                      </span>
                    )}

                    {ev.evidence.map((ref) => (
                      <span
                        key={ref.evidence_id}
                        style={{
                          padding: "2px 8px",
                          borderRadius: 6,
                          fontSize: 11,
                          fontFamily: "var(--font-mono, monospace)",
                          background: "var(--bg-elevated)",
                          color:
                            ref.verification_status === "PASS"
                              ? "var(--emerald)"
                              : ref.verification_status === "FAIL" ||
                                  ref.verification_status === "BLOCKED"
                                ? "var(--rose)"
                                : "var(--amber)",
                        }}
                      >
                        {ref.source_kind}: {ref.source_ref} [{ref.verification_status}]
                      </span>
                    ))}
                  </div>

                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    {ev.is_reversible &&
                      summary.latest_project_version > ev.project_version && (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          onClick={() => void handleRollbackPreview(ev.project_version)}
                        >
                          <RotateCcw size={12} />
                          Preview rollback to v{ev.project_version}
                        </button>
                      )}
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => setSelectedEvent(isSelected ? null : ev)}
                    >
                      {isSelected ? "Hide details" : "Inspect"}
                    </button>
                  </div>
                </div>

                {isSelected && (
                  <div
                    style={{
                      marginTop: 4,
                      padding: 10,
                      borderRadius: 8,
                      background: "var(--bg-elevated)",
                      fontSize: 11.5,
                      fontFamily: "var(--font-mono, monospace)",
                      color: "var(--text-secondary)",
                    }}
                  >
                    <div>event_id: {ev.event_id}</div>
                    <div>object_type: {ev.object_link.object_type}</div>
                    {ev.provenance_hash && <div>provenance_hash: {ev.provenance_hash}</div>}
                    {mode === "expert" && ev.prev_provenance_hash && (
                      <div>prev_provenance_hash: {ev.prev_provenance_hash}</div>
                    )}
                    {Object.keys(ev.metadata).length > 0 && (
                      <div>metadata: {JSON.stringify(ev.metadata)}</div>
                    )}
                  </div>
                )}
              </article>
            );
          })
        )}
      </div>
    </div>
  );
}
