import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  GitCommitHorizontal,
  Layers,
  PlusCircle,
  Scale,
  Search,
  ShieldAlert,
} from "lucide-react";
import { API_BASE } from "../api/client";

interface MaturityDefinition {
  level: string;
  label: string;
  summary: string;
  required_evidence: string[];
  score_alone_sufficient: boolean;
}

interface CompatibilityReport {
  outcome: string;
  reasons: string[];
  missing_adapters: string[];
  declared_required_adapters: string[];
}

interface CapabilityCard {
  capability_id: string;
  name: string;
  version: string;
  level: string;
  summary: string;
  maturity: string;
  maturity_label: string;
  maturity_evidence_verified: boolean;
  source_repository: string;
  source_commit: string;
  source_file_count: number;
  license: string;
  languages: string[];
  frameworks: string[];
  dependencies: string[];
  interface_highlights: string[];
  tests_passed: boolean;
  evidence_count: number;
  critical_findings: number;
  quarantined: boolean;
  quarantine_reason: string;
  security_status: string;
  scorecard: {
    overall_score: number;
    hard_gate_blockers: string[];
    reuse_allowed: boolean;
  };
  compatibility: CompatibilityReport;
  prior_project_count: number;
  limitations_count: number;
}

interface CapabilityDetail {
  card: CapabilityCard;
  maturity_evidence: {
    level: string;
    label: string;
    summary: string;
    score_alone_sufficient: boolean;
    required_evidence: string[];
    satisfied_evidence: string[];
    missing_evidence: string[];
    evidence_verified: boolean;
  };
  source_files: { file_path: string; symbols: string[]; start_line?: number; end_line?: number }[];
  interfaces: {
    inputs: string[];
    outputs: string[];
    api_contracts: string[];
    event_contracts: string[];
    schema_contracts: string[];
  };
  dependencies: { name: string; version_spec: string; optional: boolean }[];
  tests: {
    tests_passed: boolean;
    test_refs: string[];
    benchmarks: string[];
    evidence_refs: string[];
  };
  usage_instructions: {
    install_steps: string[];
    env_vars: string[];
    configuration: Record<string, string>;
  };
  limitations: string[];
  prior_project_usage: {
    project_id: string;
    architecture_node_id: string;
    outcome: string;
    verification_status: string;
    notes: string;
  }[];
}

interface ComparisonResponse {
  capability_ids: string[];
  shared_languages: string[];
  shared_frameworks: string[];
  shared_dependencies: string[];
  matrix: { dimension: string; values: Record<string, string>; differs: boolean }[];
  policy_warnings: string[];
}

export function IntelligenceLibraryView() {
  const [caps, setCaps] = useState<CapabilityCard[]>([]);
  const [maturityDefs, setMaturityDefs] = useState<MaturityDefinition[]>([]);
  const [query, setQuery] = useState("");
  const [maturityFilter, setMaturityFilter] = useState("ALL");
  const [licenseFilter, setLicenseFilter] = useState("ALL");
  const [targetLanguage, setTargetLanguage] = useState("");
  const [securityCleanOnly, setSecurityCleanOnly] = useState(false);
  const [hasEvidenceOnly, setHasEvidenceOnly] = useState(false);
  const [includeQuarantined, setIncludeQuarantined] = useState(false);
  const [availableLicenses, setAvailableLicenses] = useState<string[]>([]);

  const [selectedDetail, setSelectedDetail] = useState<CapabilityDetail | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [comparison, setComparison] = useState<ComparisonResponse | null>(null);

  const [blueprintProjectId, setBlueprintProjectId] = useState("proj-default");
  const [blueprintNodeId, setBlueprintNodeId] = useState("node-core-api");
  const [adapterNotes, setAdapterNotes] = useState("");
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    const params = new URLSearchParams();
    if (query.trim()) params.set("q", query.trim());
    if (maturityFilter !== "ALL") params.set("maturity", maturityFilter);
    if (licenseFilter !== "ALL") params.set("license", licenseFilter);
    if (targetLanguage.trim()) params.set("target_language", targetLanguage.trim());
    if (securityCleanOnly) params.set("security_clean", "true");
    if (hasEvidenceOnly) params.set("has_evidence", "true");
    if (includeQuarantined) params.set("include_quarantined", "true");

    const fetchLocalBridgeCaps = async (): Promise<CapabilityCard[]> => {
      try {
        const localRes = await fetch("http://127.0.0.1:8787/catalog/capabilities");
        if (!localRes.ok) return [];
        const raw = await localRes.json();
        return (raw || []).map((item: Record<string, unknown>) => {
          const src = (item.source as Record<string, unknown> | undefined) || {};
          const score = (item.scorecard as Record<string, unknown> | undefined) || {};
          const quarantined = Boolean(item.quarantined);
          return {
            capability_id: String(item.id || item.name || ""),
            name: String(item.name || "unnamed"),
            version: "1.0.0",
            level: String(item.level || "L3"),
            summary: String(item.summary || ""),
            maturity: String(item.maturity || "L3"),
            maturity_label: String(item.maturity || "L3"),
            maturity_evidence_verified: !quarantined,
            source_repository: String(src.repository || ""),
            source_commit: String(src.commit || ""),
            source_file_count: 1,
            license: String(src.license || "unknown"),
            languages: [],
            frameworks: [],
            dependencies: [],
            interface_highlights: [],
            tests_passed: !quarantined,
            evidence_count: 1,
            critical_findings: 0,
            quarantined,
            quarantine_reason: quarantined ? `Copyleft license (${String(src.license || "unknown")})` : "",
            security_status: quarantined ? "quarantined" : "clean",
            scorecard: {
              overall_score: Number(score.overall_score || (quarantined ? 50 : 90)),
              hard_gate_blockers: quarantined ? ["copyleft_license"] : [],
              reuse_allowed: score.reuse_allowed !== false && !quarantined,
            },
            compatibility: {
              outcome: quarantined ? "blocked" : "compatible",
              reasons: [],
              missing_adapters: [],
              declared_required_adapters: [],
            },
            prior_project_count: 0,
            limitations_count: 0,
          } as unknown as CapabilityCard;
        });
      } catch {
        return [];
      }
    };

    const mergeWithLocal = (base: CapabilityCard[], local: CapabilityCard[]): CapabilityCard[] => {
      const merged: CapabilityCard[] = [];
      const seen = new Set<string>();
      for (const item of [...base, ...local]) {
        const key = (item.capability_id || item.name || "").toLowerCase();
        if (!key || seen.has(key)) continue;
        if (query.trim()) {
          const q = query.trim().toLowerCase();
          if (
            !item.name.toLowerCase().includes(q) &&
            !item.summary.toLowerCase().includes(q) &&
            !item.source_repository.toLowerCase().includes(q)
          ) {
            continue;
          }
        }
        if (maturityFilter !== "ALL" && item.maturity !== maturityFilter) continue;
        if (licenseFilter !== "ALL" && item.license !== licenseFilter) continue;
        seen.add(key);
        merged.push(item);
      }
      return merged;
    };

    const localCaps = await fetchLocalBridgeCaps();

    try {
      const qs = params.toString();
      const url = qs ? `${API_BASE}/api/v1/ux/capability-explorer?${qs}` : `${API_BASE}/api/v1/ux/capability-explorer`;
      const res = await fetch(url);
      if (res.ok) {
        const data = await res.json();
        const explorerCaps = Array.isArray(data.capabilities) ? data.capabilities : [];
        if (data.maturity_definitions) {
          setMaturityDefs(data.maturity_definitions);
        }
        // Only short-circuit if the explorer actually returned capabilities;
        // otherwise fall through to the canonical PostgreSQL /api/v1/capabilities catalog.
        if (explorerCaps.length > 0) {
          setCaps(mergeWithLocal(explorerCaps, localCaps));
          const lics = new Set<string>(data.available_licenses || []);
          localCaps.forEach((c) => { if (c.license) lics.add(c.license); });
          setAvailableLicenses(Array.from(lics).sort());
          return;
        }
      }
    } catch {
      // fall back to canonical catalog route if explorer endpoint unavailable
    }

    try {
      const res = await fetch(`${API_BASE}/api/v1/capabilities?limit=1000`);
      if (res.ok) {
        const raw = await res.json();
        const mapped: CapabilityCard[] = (raw || []).map((item: Record<string, unknown>) => ({
          capability_id: String(item.id || item.name || ""),
          name: String(item.name || "unnamed"),
          version: String(item.version || "1.0.0"),
          level: String(item.level || "component"),
          summary: String(item.summary || ""),
          maturity: String(item.maturity || "L0"),
          maturity_label: String(item.maturity || "L0"),
          maturity_evidence_verified: false,
          source_repository: String((item.source as Record<string, unknown> | undefined)?.repository || ""),
          source_commit: String((item.source as Record<string, unknown> | undefined)?.commit || ""),
          source_file_count: 0,
          license: String((item.source as Record<string, unknown> | undefined)?.license || "unknown"),
          languages: [],
          frameworks: [],
          dependencies: [],
          interface_highlights: [],
          tests_passed: false,
          evidence_count: 0,
          critical_findings: 0,
          quarantined: Boolean(item.quarantined),
          quarantine_reason: String(item.quarantine_reason || ""),
          security_status: item.quarantined ? "quarantined" : "clean",
          scorecard: {
            overall_score: Number((item.scorecard as Record<string, unknown> | undefined)?.overall_score || 0),
            hard_gate_blockers: [],
            reuse_allowed: Boolean((item.scorecard as Record<string, unknown> | undefined)?.reuse_allowed),
          },
          compatibility: {
            outcome: "not_evaluated",
            reasons: [],
            missing_adapters: [],
            declared_required_adapters: [],
          },
          prior_project_count: 0,
          limitations_count: 0,
        }));
        setCaps(mergeWithLocal(mapped, localCaps));
        return;
      }
    } catch {
      // ignore offline
    }
    if (localCaps.length > 0) {
      setCaps(mergeWithLocal([], localCaps));
    }
  }, [
    query,
    maturityFilter,
    licenseFilter,
    targetLanguage,
    securityCleanOnly,
    hasEvidenceOnly,
    includeQuarantined,
  ]);

  useEffect(() => {
    void load();
  }, [load]);

  async function inspectCapability(capabilityId: string) {
    setStatusMessage(null);
    const qs = targetLanguage.trim()
      ? `?target_language=${encodeURIComponent(targetLanguage.trim())}`
      : "";
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/capability-explorer/${encodeURIComponent(capabilityId)}${qs}`);
      if (res.ok) {
        setSelectedDetail(await res.json());
      }
    } catch {
      setStatusMessage("Unable to load capability details.");
    }
  }

  function toggleCompare(capabilityId: string) {
    setCompareIds((prev) =>
      prev.includes(capabilityId)
        ? prev.filter((id) => id !== capabilityId)
        : prev.length < 6
          ? [...prev, capabilityId]
          : prev
    );
  }

  async function runComparison() {
    if (compareIds.length < 2) return;
    setStatusMessage(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/capability-explorer/compare`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          capability_ids: compareIds,
          target_stack: targetLanguage.trim() ? { language: targetLanguage.trim() } : {},
        }),
      });
      if (res.ok) {
        setComparison(await res.json());
      } else {
        const err = await res.json().catch(() => ({}));
        setStatusMessage(err.detail || "Comparison failed.");
      }
    } catch {
      setStatusMessage("Comparison request failed.");
    }
  }

  async function attachToBlueprint(capabilityId: string) {
    setStatusMessage(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/ux/capability-explorer/attach-blueprint`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          project_id: blueprintProjectId.trim() || "proj-default",
          capability_id: capabilityId,
          architecture_node_id: blueprintNodeId.trim() || "node-core-api",
          adapter_notes: adapterNotes.trim(),
          actor: "engineer",
          target_stack: targetLanguage.trim() ? { language: targetLanguage.trim() } : {},
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (res.ok) {
        setStatusMessage(
          `Attached to Blueprint node ${body.attachment?.architecture_node_id} (provenance ${body.provenance?.provenance_id}).`
        );
        void inspectCapability(capabilityId);
        void load();
      } else {
        setStatusMessage(body.detail || "Blueprint attachment rejected by policy.");
      }
    } catch {
      setStatusMessage("Failed to attach capability to Blueprint.");
    }
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ padding: 18, display: "flex", flexDirection: "column", gap: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
          <div>
            <h2 style={{ margin: "0 0 4px 0" }}>Capability Explorer (UI-16)</h2>
            <p style={{ margin: 0, fontSize: 12.5, opacity: 0.75 }}>
              {caps.length} matching capabilities with evidence-backed L0–L5 maturity, source provenance, compatibility, and Blueprint attachment.
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <button
              type="button"
              disabled={compareIds.length < 2}
              onClick={() => void runComparison()}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "6px 12px",
                borderRadius: 8,
                border: "1px solid var(--border-subtle)",
                background: compareIds.length >= 2 ? "var(--accent)" : "var(--bg-elevated)",
                color: compareIds.length >= 2 ? "#ffffff" : "var(--text-secondary)",
                cursor: compareIds.length >= 2 ? "pointer" : "not-allowed",
                fontSize: 12.5,
                fontWeight: 600,
              }}
            >
              <Scale size={14} />
              Compare ({compareIds.length})
            </button>
          </div>
        </div>

        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, border: "1px solid var(--border-subtle)", borderRadius: 8, padding: "6px 10px", flex: "1 1 240px" }}>
            <Search size={14} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search by goal, interface, language, framework, or dependency..."
              style={{ background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 13, width: "100%" }}
            />
          </div>
          <select
            aria-label="Filter by maturity"
            value={maturityFilter}
            onChange={(e) => setMaturityFilter(e.target.value)}
            style={{ padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-surface)", color: "var(--text-primary)" }}
          >
            <option value="ALL">All Maturity</option>
            <option value="L5">L5 Production Hardened</option>
            <option value="L4">L4 Composed &amp; Proven</option>
            <option value="L3">L3 Verified</option>
            <option value="L2">L2 Contracted</option>
            <option value="L1">L1 Extracted</option>
            <option value="L0">L0 Discovered</option>
          </select>
          <select
            aria-label="Filter by license"
            value={licenseFilter}
            onChange={(e) => setLicenseFilter(e.target.value)}
            style={{ padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-surface)", color: "var(--text-primary)" }}
          >
            <option value="ALL">All Licenses</option>
            {availableLicenses.map((lic) => (
              <option key={lic} value={lic}>
                {lic}
              </option>
            ))}
          </select>
          <input
            value={targetLanguage}
            onChange={(e) => setTargetLanguage(e.target.value)}
            placeholder="Target stack language (e.g. python)"
            style={{ padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-surface)", color: "var(--text-primary)", fontSize: 12.5, width: 210 }}
          />
          <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 12 }}>
            <input type="checkbox" checked={securityCleanOnly} onChange={(e) => setSecurityCleanOnly(e.target.checked)} />
            Security clean
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 12 }}>
            <input type="checkbox" checked={hasEvidenceOnly} onChange={(e) => setHasEvidenceOnly(e.target.checked)} />
            Has evidence
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 12 }}>
            <input type="checkbox" checked={includeQuarantined} onChange={(e) => setIncludeQuarantined(e.target.checked)} />
            Show quarantined
          </label>
        </div>

        {statusMessage && (
          <div style={{ padding: "8px 12px", borderRadius: 8, background: "var(--bg-elevated)", fontSize: 12.5 }}>
            {statusMessage}
          </div>
        )}
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))", gap: 14 }}>
        {caps.map((c) => {
          const isCompared = compareIds.includes(c.capability_id);
          const isVerified = ["L3", "L4", "L5"].includes(c.maturity);
          return (
            <div key={c.capability_id} className="card" style={{ padding: 16, display: "flex", flexDirection: "column", gap: 8 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                <strong style={{ fontSize: 14 }}>{c.name}</strong>
                <span
                  style={{
                    fontSize: 11,
                    padding: "2px 8px",
                    borderRadius: 999,
                    background: isVerified ? "rgba(16,185,129,0.16)" : "rgba(217,119,6,0.16)",
                    color: isVerified ? "#10b981" : "#d97706",
                    fontWeight: 700,
                  }}
                >
                  {c.maturity}
                </span>
              </div>
              <div style={{ fontSize: 12.5, opacity: 0.78 }}>{c.summary || "No summary recorded."}</div>
              <div style={{ fontSize: 11.5, opacity: 0.72, display: "flex", flexWrap: "wrap", gap: 8 }}>
                <span>License: {c.license}</span>
                <span>Commit: {c.source_commit ? c.source_commit.slice(0, 8) : "unpinned"}</span>
                <span>Compat: {c.compatibility.outcome}</span>
              </div>
              <div style={{ fontSize: 11.5, opacity: 0.72, display: "flex", justifyContent: "space-between", marginTop: "auto", paddingTop: 6 }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                  {c.scorecard.reuse_allowed ? <CheckCircle2 size={12} color="#10b981" /> : <ShieldAlert size={12} color="#d97706" />}
                  Score: {c.scorecard.overall_score} · Evidence: {c.evidence_count}
                </span>
                <span>Used: {c.prior_project_count}</span>
              </div>
              <div style={{ display: "flex", gap: 8, paddingTop: 6 }}>
                <button
                  type="button"
                  onClick={() => void inspectCapability(c.capability_id)}
                  style={{ flex: 1, padding: "5px 10px", borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-elevated)", color: "var(--text-primary)", cursor: "pointer", fontSize: 12 }}
                >
                  Inspect
                </button>
                <button
                  type="button"
                  onClick={() => toggleCompare(c.capability_id)}
                  style={{
                    padding: "5px 10px",
                    borderRadius: 6,
                    border: "1px solid var(--border-subtle)",
                    background: isCompared ? "var(--accent)" : "transparent",
                    color: isCompared ? "#ffffff" : "var(--text-secondary)",
                    cursor: "pointer",
                    fontSize: 12,
                  }}
                >
                  {isCompared ? "Selected" : "Compare"}
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {comparison && (
        <div className="card" style={{ padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3 style={{ margin: 0, display: "inline-flex", alignItems: "center", gap: 6 }}>
              <Scale size={16} /> Side-by-Side Comparison ({comparison.capability_ids.length})
            </h3>
            <button
              type="button"
              onClick={() => setComparison(null)}
              style={{ padding: "4px 10px", borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-elevated)", color: "var(--text-primary)", cursor: "pointer", fontSize: 12 }}
            >
              Close
            </button>
          </div>
          {comparison.policy_warnings.length > 0 && (
            <div style={{ padding: "8px 12px", borderRadius: 8, background: "rgba(217,119,6,0.14)", fontSize: 12 }}>
              {comparison.policy_warnings.join(" | ")}
            </div>
          )}
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
              <thead>
                <tr>
                  <th style={{ textAlign: "left", padding: "8px" }}>Dimension</th>
                  {comparison.capability_ids.map((id) => (
                    <th key={id} style={{ textAlign: "left", padding: "8px" }}>
                      {id}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {comparison.matrix.map((row) => (
                  <tr key={row.dimension} style={{ borderTop: "1px solid var(--border-subtle)" }}>
                    <td style={{ padding: "8px", fontWeight: 600 }}>{row.dimension}</td>
                    {comparison.capability_ids.map((id) => (
                      <td key={id} style={{ padding: "8px" }}>
                        {row.values[id]}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {selectedDetail && (
        <div className="card" style={{ padding: 18, display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
            <div>
              <h3 style={{ margin: "0 0 4px 0", display: "inline-flex", alignItems: "center", gap: 6 }}>
                <Layers size={16} /> {selectedDetail.card.name} ({selectedDetail.card.maturity})
              </h3>
              <div style={{ fontSize: 12, opacity: 0.75, display: "inline-flex", alignItems: "center", gap: 6 }}>
                <GitCommitHorizontal size={13} />
                {selectedDetail.card.source_repository || "unspecified-repo"} @{" "}
                {selectedDetail.card.source_commit || "unpinned"} · {selectedDetail.card.license}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setSelectedDetail(null)}
              style={{ padding: "4px 10px", borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-elevated)", color: "var(--text-primary)", cursor: "pointer", fontSize: 12 }}
            >
              Close Inspector
            </button>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 12, fontSize: 12.5 }}>
            <div style={{ padding: 12, borderRadius: 8, background: "var(--bg-elevated)" }}>
              <strong>Maturity Evidence ({selectedDetail.maturity_evidence.label})</strong>
              <p style={{ margin: "6px 0", opacity: 0.8 }}>{selectedDetail.maturity_evidence.summary}</p>
              <div>Satisfied: {selectedDetail.maturity_evidence.satisfied_evidence.join(", ") || "None"}</div>
              <div>Missing: {selectedDetail.maturity_evidence.missing_evidence.join(", ") || "None"}</div>
            </div>
            <div style={{ padding: 12, borderRadius: 8, background: "var(--bg-elevated)" }}>
              <strong>Source Files &amp; Interfaces</strong>
              <div>Files: {selectedDetail.source_files.map((sf) => sf.file_path).join(", ") || "None indexed"}</div>
              <div>APIs: {selectedDetail.interfaces.api_contracts.join(", ") || "None declared"}</div>
              <div>Dependencies: {selectedDetail.dependencies.map((d) => `${d.name}${d.version_spec}`).join(", ") || "None"}</div>
            </div>
            <div style={{ padding: 12, borderRadius: 8, background: "var(--bg-elevated)" }}>
              <strong>Compatibility &amp; Limitations</strong>
              <div>Outcome: {selectedDetail.card.compatibility.outcome}</div>
              <div>Missing Adapters: {selectedDetail.card.compatibility.missing_adapters.join(", ") || "None"}</div>
              <div>Limitations: {selectedDetail.limitations.join("; ") || "None recorded"}</div>
            </div>
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", paddingTop: 6, borderTop: "1px solid var(--border-subtle)" }}>
            <input
              value={blueprintProjectId}
              onChange={(e) => setBlueprintProjectId(e.target.value)}
              placeholder="Project ID"
              style={{ padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-surface)", color: "var(--text-primary)", fontSize: 12 }}
            />
            <input
              value={blueprintNodeId}
              onChange={(e) => setBlueprintNodeId(e.target.value)}
              placeholder="Blueprint Node ID"
              style={{ padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-surface)", color: "var(--text-primary)", fontSize: 12 }}
            />
            <input
              value={adapterNotes}
              onChange={(e) => setAdapterNotes(e.target.value)}
              placeholder="Adapter / provenance notes"
              style={{ padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border-subtle)", background: "var(--bg-surface)", color: "var(--text-primary)", fontSize: 12, flex: "1 1 200px" }}
            />
            <button
              type="button"
              onClick={() => void attachToBlueprint(selectedDetail.card.capability_id)}
              style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 12px", borderRadius: 6, border: "none", background: "var(--accent)", color: "#ffffff", cursor: "pointer", fontSize: 12.5, fontWeight: 600 }}
            >
              <PlusCircle size={14} /> Add to Blueprint
            </button>
          </div>
        </div>
      )}

      {maturityDefs.length > 0 && (
        <div className="card" style={{ padding: 16 }}>
          <h3 style={{ margin: "0 0 8px 0", fontSize: 14 }}>L0–L5 Maturity Definitions (Score Alone Is Never Sufficient)</h3>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 10, fontSize: 12 }}>
            {maturityDefs.map((def) => (
              <div key={def.level} style={{ padding: 10, borderRadius: 8, background: "var(--bg-elevated)" }}>
                <strong>{def.label}</strong>
                <p style={{ margin: "4px 0", opacity: 0.78 }}>{def.summary}</p>
                <div style={{ opacity: 0.7 }}>Required: {def.required_evidence.join(", ")}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
