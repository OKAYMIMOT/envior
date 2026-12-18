import { useCallback, useEffect, useState } from "react";
import { CheckCircle2, Handshake, Package, RefreshCw, Truck } from "lucide-react";
import { API_BASE } from "../api/client";

interface ResourceItem {
  id: string;
  name: string;
  kind: string;
  category: string;
  unit: string;
  storage_location: string;
  condition: string;
  quantity_total: number;
  quantity_reserved: number;
  quantity_distributed: number;
  quantity_available: number;
  serial_number?: string | null;
  estimated_market_value: number;
  recorded_contribution_value: number;
  is_fictional?: boolean;
}

interface MatchItem {
  id: string;
  need_id: string;
  resource_id: string;
  resource_name: string;
  recommended_quantity: number;
  score: number;
  explanation: string[];
  status: string;
  approved_by?: string | null;
}

interface PartnerItem {
  id: string;
  org_a: string;
  org_b: string;
  org_b_name: string;
  status: string;
  shared_categories: string[];
  data_sharing_scope: string;
}

interface TransferItem {
  id: string;
  from_org: string;
  to_org: string;
  resource_name: string;
  quantity: number;
  status: string;
  approved_by?: string | null;
  received_by?: string | null;
}

interface DeliveryItem {
  id: string;
  assignment_type: string;
  driver_name: string;
  scheduled_window: string;
  destination: string;
  status: string;
  proof_of_delivery?: string | null;
  failure_reason?: string | null;
}

interface ImpactReport {
  tenant_id: string;
  inventory: {
    total_lots: number;
    total_assets: number;
    quantity_available: number;
    quantity_reserved: number;
    quantity_distributed: number;
  };
  valuation: {
    estimated_market_value_usd: number;
    recorded_contribution_value_usd: number;
    actual_financial_transactions_usd: number;
    valuation_note: string;
  };
  impact: {
    partner_orgs_supported: number;
    households_served: number;
    completed_deliveries: number;
    failed_deliveries: number;
    collection_efficiency_pct: number;
  };
  audit_events_count: number;
}

interface NetworkSnapshot {
  tenant_id: string;
  resources: ResourceItem[];
  matches: MatchItem[];
  partners: PartnerItem[];
  transfers: TransferItem[];
  deliveries: DeliveryItem[];
  impact_report: ImpactReport;
}

type TabKey = "inventory" | "matching" | "partners" | "logistics";

export function ResourceNetworkView() {
  const [snapshot, setSnapshot] = useState<NetworkSnapshot | null>(null);
  const [tab, setTab] = useState<TabKey>("inventory");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const loadSnapshot = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await fetch(`${API_BASE}/api/v1/resource-network/snapshot?tenant_id=org-harborlight-demo`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = (await resp.json()) as NetworkSnapshot;
      setSnapshot(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load resource network snapshot");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot]);

  const handleApproveMatch = async (matchId: string) => {
    setActionNotice(null);
    try {
      const resp = await fetch(`${API_BASE}/api/v1/resource-network/matches/${matchId}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tenant_id: "org-harborlight-demo", approver: "ops-reviewer" }),
      });
      if (!resp.ok) {
        const body = await resp.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${resp.status}`);
      }
      setActionNotice(`Approved allocation ${matchId} (human-verified).`);
      await loadSnapshot();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
    }
  };

  if (loading && !snapshot) {
    return (
      <div style={{ padding: 24, color: "var(--text-secondary)" }}>
        Loading Resource Distribution &amp; Nonprofit Network...
      </div>
    );
  }

  const impact = snapshot?.impact_report;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16, padding: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 20 }}>Resource Distribution &amp; Nonprofit Network</h2>
          <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--text-secondary)" }}>
            Phase 5 (PR 1.5) · Universal Resource Engine, Explainable Matching, Partner Transfers, Logistics &amp; Impact Reporting
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadSnapshot()}
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "8px 12px",
            borderRadius: 8,
            border: "1px solid var(--border-subtle)",
            background: "var(--surface-elevated)",
            color: "var(--text-primary)",
            cursor: "pointer",
          }}
        >
          <RefreshCw size={14} />
          Refresh
        </button>
      </div>

      {error && (
        <div style={{ padding: 12, borderRadius: 8, border: "1px solid #ef4444", color: "#ef4444", fontSize: 13 }}>
          {error}
        </div>
      )}
      {actionNotice && (
        <div style={{ padding: 12, borderRadius: 8, border: "1px solid #22c55e", color: "#22c55e", fontSize: 13 }}>
          {actionNotice}
        </div>
      )}

      {impact && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 12 }}>
          <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--surface-elevated)" }}>
            <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Available / Distributed</div>
            <div style={{ fontSize: 22, fontWeight: 700, marginTop: 4 }}>
              {impact.inventory.quantity_available} / {impact.inventory.quantity_distributed}
            </div>
            <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 4 }}>
              {impact.inventory.total_lots} lots · {impact.inventory.total_assets} tracked assets
            </div>
          </div>
          <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--surface-elevated)" }}>
            <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Est. Market vs Recorded Value</div>
            <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4 }}>
              ${impact.valuation.estimated_market_value_usd.toLocaleString()} / ${impact.valuation.recorded_contribution_value_usd.toLocaleString()}
            </div>
            <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 4 }}>
              Financial txns: ${impact.valuation.actual_financial_transactions_usd.toFixed(2)}
            </div>
          </div>
          <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--surface-elevated)" }}>
            <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Partner Orgs &amp; Households</div>
            <div style={{ fontSize: 22, fontWeight: 700, marginTop: 4 }}>
              {impact.impact.partner_orgs_supported} orgs · {impact.impact.households_served} HH
            </div>
            <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 4 }}>
              Tenant: {impact.tenant_id}
            </div>
          </div>
          <div style={{ padding: 14, borderRadius: 10, border: "1px solid var(--border-subtle)", background: "var(--surface-elevated)" }}>
            <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>Delivery Efficiency</div>
            <div style={{ fontSize: 22, fontWeight: 700, marginTop: 4 }}>
              {impact.impact.collection_efficiency_pct}%
            </div>
            <div style={{ fontSize: 11, color: "var(--text-secondary)", marginTop: 4 }}>
              {impact.impact.completed_deliveries} delivered · {impact.impact.failed_deliveries} failed
            </div>
          </div>
        </div>
      )}

      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {(
          [
            { key: "inventory", label: "Inventory & Assets", icon: Package },
            { key: "matching", label: "Resource Matching", icon: CheckCircle2 },
            { key: "partners", label: "Partner Network", icon: Handshake },
            { key: "logistics", label: "Logistics & Delivery", icon: Truck },
          ] as const
        ).map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              padding: "8px 14px",
              borderRadius: 8,
              border: "1px solid var(--border-subtle)",
              background: tab === key ? "var(--accent-primary, #6b4c35)" : "var(--surface-elevated)",
              color: tab === key ? "#ffffff" : "var(--text-primary)",
              cursor: "pointer",
              fontSize: 13,
              fontWeight: 600,
            }}
          >
            <Icon size={14} />
            {label}
          </button>
        ))}
      </div>

      {tab === "inventory" && snapshot && (
        <div style={{ display: "grid", gap: 10 }}>
          {snapshot.resources.map((r) => (
            <div
              key={r.id}
              style={{
                padding: 14,
                borderRadius: 10,
                border: "1px solid var(--border-subtle)",
                background: "var(--surface-elevated)",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 8,
              }}
            >
              <div>
                <div style={{ fontWeight: 600 }}>
                  {r.name}{" "}
                  <span style={{ fontSize: 11, opacity: 0.75 }}>
                    ({r.kind} · {r.category} · {r.condition})
                  </span>
                </div>
                <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                  Location: {r.storage_location}
                  {r.serial_number ? ` · Serial: ${r.serial_number}` : ""}
                </div>
              </div>
              <div style={{ textAlign: "right", fontSize: 13 }}>
                <div>
                  <strong>{r.quantity_available}</strong> {r.unit} available (reserved: {r.quantity_reserved}, dist: {r.quantity_distributed})
                </div>
                <div style={{ fontSize: 11, color: "var(--text-secondary)" }}>
                  Est. MV: ${r.estimated_market_value} · Recorded: ${r.recorded_contribution_value}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === "matching" && snapshot && (
        <div style={{ display: "grid", gap: 10 }}>
          {snapshot.matches.map((m) => (
            <div
              key={m.id}
              style={{
                padding: 14,
                borderRadius: 10,
                border: "1px solid var(--border-subtle)",
                background: "var(--surface-elevated)",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 10,
              }}
            >
              <div>
                <div style={{ fontWeight: 600 }}>
                  {m.resource_name} — Qty {m.recommended_quantity} · Score {(m.score * 100).toFixed(0)}%
                </div>
                <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: 12, color: "var(--text-secondary)" }}>
                  {m.explanation.map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              </div>
              <div>
                {m.status === "pending_approval" ? (
                  <button
                    type="button"
                    onClick={() => void handleApproveMatch(m.id)}
                    style={{
                      padding: "8px 12px",
                      borderRadius: 8,
                      border: "none",
                      background: "#16a34a",
                      color: "#ffffff",
                      fontWeight: 600,
                      cursor: "pointer",
                    }}
                  >
                    Approve Allocation
                  </button>
                ) : (
                  <span style={{ fontSize: 12, fontWeight: 600, color: "#22c55e" }}>
                    {m.status.toUpperCase()} {m.approved_by ? `by ${m.approved_by}` : ""}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {tab === "partners" && snapshot && (
        <div style={{ display: "grid", gap: 12 }}>
          <div>
            <h3 style={{ margin: "0 0 8px", fontSize: 15 }}>Active Partner Agreements</h3>
            {snapshot.partners.map((p) => (
              <div
                key={p.id}
                style={{
                  padding: 12,
                  borderRadius: 10,
                  border: "1px solid var(--border-subtle)",
                  background: "var(--surface-elevated)",
                  marginBottom: 8,
                }}
              >
                <div style={{ fontWeight: 600 }}>
                  {p.org_b_name} ({p.org_b}) · <span style={{ color: "#22c55e" }}>{p.status}</span>
                </div>
                <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                  Shared categories: {p.shared_categories.join(", ")} · Scope: {p.data_sharing_scope}
                </div>
              </div>
            ))}
          </div>
          <div>
            <h3 style={{ margin: "0 0 8px", fontSize: 15 }}>Cross-Organization Transfers</h3>
            {snapshot.transfers.map((t) => (
              <div
                key={t.id}
                style={{
                  padding: 12,
                  borderRadius: 10,
                  border: "1px solid var(--border-subtle)",
                  background: "var(--surface-elevated)",
                  marginBottom: 8,
                }}
              >
                <div style={{ fontWeight: 600 }}>
                  {t.resource_name} (Qty {t.quantity}) · {t.from_org} &rarr; {t.to_org}
                </div>
                <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 2 }}>
                  Status: <strong>{t.status}</strong>
                  {t.approved_by ? ` · Approved by ${t.approved_by}` : ""}
                  {t.received_by ? ` · Received by ${t.received_by}` : ""}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "logistics" && snapshot && (
        <div style={{ display: "grid", gap: 10 }}>
          {snapshot.deliveries.map((d) => (
            <div
              key={d.id}
              style={{
                padding: 14,
                borderRadius: 10,
                border: "1px solid var(--border-subtle)",
                background: "var(--surface-elevated)",
              }}
            >
              <div style={{ fontWeight: 600 }}>
                [{d.assignment_type.toUpperCase()}] {d.destination} · {d.status.toUpperCase()}
              </div>
              <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                Driver: {d.driver_name} · Window: {d.scheduled_window}
                {d.proof_of_delivery ? ` · PoD: ${d.proof_of_delivery}` : ""}
                {d.failure_reason ? ` · Failure: ${d.failure_reason}` : ""}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
