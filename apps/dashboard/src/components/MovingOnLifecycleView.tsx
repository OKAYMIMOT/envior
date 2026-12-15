import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Package,
  RefreshCw,
  Send,
  ShieldCheck,
  Truck,
} from "lucide-react";
import {
  createMovingOnCredential,
  createMovingOnOutboxEvent,
  dispatchMovingOnOutboxEvent,
  fetchMovingOnDonations,
  fetchMovingOnHealth,
  fetchMovingOnInventory,
  type MovingOnDonation,
  type MovingOnHealth,
  type MovingOnInventoryRecord,
} from "../api/client";

const DEFAULT_ORG_ID = "org-harborlight-pilot";

export function MovingOnLifecycleView() {
  const [orgId, setOrgId] = useState(DEFAULT_ORG_ID);
  const [health, setHealth] = useState<MovingOnHealth | null>(null);
  const [donations, setDonations] = useState<MovingOnDonation[]>([]);
  const [inventory, setInventory] = useState<MovingOnInventoryRecord[]>([]);
  const [loading, setLoading] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    try {
      const [h, d, inv] = await Promise.all([
        fetchMovingOnHealth(),
        fetchMovingOnDonations(orgId),
        fetchMovingOnInventory(orgId),
      ]);
      setHealth(h);
      setDonations(d.donations || []);
      setInventory(inv.inventory || []);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to load MovingOn lifecycle state");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, [orgId]);

  async function handleProvisionAndSendSample() {
    setStatusMsg(null);
    try {
      await createMovingOnCredential(orgId, "MovingOn Pilot Gateway");
      const outbox = await createMovingOnOutboxEvent({
        estate_ref: `EST-${Date.now().toString().slice(-5)}`,
        donation_ref: `MVON-${Date.now().toString().slice(-5)}`,
        destination_org_id: orgId,
        payload: {
          donor_name: "Fictional Estate Representative",
          summary: "Dining Table & Household Goods",
          category: "furniture",
          quantity: 3,
          condition: "good",
          estimated_market_value: 450,
        },
      });
      const eventId = String(outbox.event_id || "");
      if (eventId) {
        await dispatchMovingOnOutboxEvent(eventId);
        setStatusMsg(`Signed event ${eventId} delivered to Harborlight Inbox.`);
      }
      await refresh();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to dispatch MovingOn event");
    }
  }

  return (
    <div style={{ padding: "24px", display: "flex", flexDirection: "column", gap: "20px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px" }}>
        <div>
          <h2 style={{ margin: 0, fontSize: "20px", fontWeight: 700 }}>
            MovingOn Integration &amp; Donation Lifecycle
          </h2>
          <p style={{ margin: "4px 0 0", fontSize: "13px", opacity: 0.75 }}>
            PR 1.4 · Phase 4: Integration Gateway, Outbox/Inbox, Donation Review, Pickup, Inspection &amp; Inventory Conversion
          </p>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
          <input
            value={orgId}
            onChange={(e) => setOrgId(e.target.value)}
            aria-label="Organization ID"
            style={{
              padding: "6px 10px",
              borderRadius: "6px",
              border: "1px solid var(--border-subtle, #333)",
              background: "var(--bg-surface, #16181d)",
              color: "inherit",
              fontSize: "13px",
            }}
          />
          <button
            type="button"
            onClick={() => void handleProvisionAndSendSample()}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              padding: "7px 12px",
              borderRadius: "6px",
              border: "none",
              background: "#6b4c35",
              color: "#fff",
              cursor: "pointer",
              fontSize: "13px",
              fontWeight: 600,
            }}
          >
            <Send size={14} /> Send Signed Test Event
          </button>
          <button
            type="button"
            onClick={() => void refresh()}
            disabled={loading}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              padding: "7px 12px",
              borderRadius: "6px",
              border: "1px solid var(--border-subtle, #333)",
              background: "transparent",
              color: "inherit",
              cursor: "pointer",
              fontSize: "13px",
            }}
          >
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      {statusMsg && (
        <div
          style={{
            padding: "10px 14px",
            borderRadius: "8px",
            border: "1px solid #6b4c35",
            fontSize: "13px",
          }}
        >
          {statusMsg}
        </div>
      )}

      {/* Health Summary Cards */}
      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))",
          gap: "12px",
        }}
      >
        {[
          { label: "Gateway Status", value: health?.status ?? "—", icon: ShieldCheck },
          { label: "Active Credentials", value: health?.active_credentials ?? 0, icon: ShieldCheck },
          { label: "Outbox / Inbox", value: `${health?.outbox_total ?? 0} / ${health?.inbox_total ?? 0}`, icon: Send },
          { label: "Donations", value: health?.donations_total ?? 0, icon: Package },
          { label: "Pickups / Inspections", value: `${health?.pickups_total ?? 0} / ${health?.inspections_total ?? 0}`, icon: Truck },
          { label: "Converted Inventory", value: health?.inventory_records_total ?? 0, icon: CheckCircle2 },
        ].map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              style={{
                padding: "14px",
                borderRadius: "10px",
                border: "1px solid var(--border-subtle, #2b2f3a)",
                background: "var(--bg-surface, rgba(255,255,255,0.03))",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "6px", fontSize: "12px", opacity: 0.7 }}>
                <Icon size={14} /> {card.label}
              </div>
              <div style={{ marginTop: "6px", fontSize: "20px", fontWeight: 700 }}>{card.value}</div>
            </div>
          );
        })}
      </div>

      {/* Donations Table */}
      <div
        style={{
          padding: "16px",
          borderRadius: "10px",
          border: "1px solid var(--border-subtle, #2b2f3a)",
        }}
      >
        <h3 style={{ margin: "0 0 12px", fontSize: "15px" }}>
          Donation Intake &amp; Lifecycle ({donations.length})
        </h3>
        {donations.length === 0 ? (
          <p style={{ margin: 0, fontSize: "13px", opacity: 0.7 }}>
            No donations recorded for {orgId} yet. Click "Send Signed Test Event" to run a signed MovingOn outbox-to-inbox delivery.
          </p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            {donations.map((don) => (
              <div
                key={don.donation_id}
                style={{
                  padding: "10px 12px",
                  borderRadius: "8px",
                  border: "1px solid var(--border-subtle, #2b2f3a)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  flexWrap: "wrap",
                  gap: "8px",
                }}
              >
                <div>
                  <div style={{ fontWeight: 600, fontSize: "14px" }}>
                    {don.donation_id} · {don.donor_name}
                  </div>
                  <div style={{ fontSize: "12px", opacity: 0.75 }}>
                    Source: {don.source} · Items: {don.items.length}
                  </div>
                </div>
                <span
                  style={{
                    padding: "3px 9px",
                    borderRadius: "999px",
                    fontSize: "12px",
                    fontWeight: 600,
                    background: "rgba(107, 76, 53, 0.2)",
                  }}
                >
                  {don.status}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Converted Inventory Lineage */}
      <div
        style={{
          padding: "16px",
          borderRadius: "10px",
          border: "1px solid var(--border-subtle, #2b2f3a)",
        }}
      >
        <h3 style={{ margin: "0 0 12px", fontSize: "15px" }}>
          Converted Inventory Lineage ({inventory.length})
        </h3>
        {inventory.length === 0 ? (
          <p style={{ margin: 0, fontSize: "13px", opacity: 0.7 }}>
            Only physically received and accepted items appear here after inspection and conversion.
          </p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            {inventory.map((inv) => (
              <div
                key={inv.inventory_id}
                style={{
                  padding: "10px 12px",
                  borderRadius: "8px",
                  border: "1px solid var(--border-subtle, #2b2f3a)",
                  display: "flex",
                  justifyContent: "space-between",
                  fontSize: "13px",
                }}
              >
                <span>
                  <strong>{inv.inventory_id}</strong> · {inv.description} (qty {inv.quantity_available})
                </span>
                <span style={{ opacity: 0.75 }}>
                  Source: {inv.source_donation_id} / {inv.source_item_id}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
