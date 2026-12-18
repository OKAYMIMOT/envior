import React, { useCallback, useEffect, useState } from "react";
import { API_BASE } from "../api/client";

interface IntegrationEventRecord {
  event_id: string;
  event_type: string;
  schema_version: string;
  source_system: string;
  target_system: string;
  organization_id: string;
  sequence_number: number;
  status: string;
  attempts: number;
  max_retries: number;
  reordered: boolean;
  last_error?: string | null;
  received_at: string;
}

interface BoundaryCheckResult {
  check_id: string;
  source_system: string;
  target_system: string;
  isolated: boolean;
  violations: string[];
  checked_at: string;
}

interface IntegrationSummary {
  total_received: number;
  processed: number;
  duplicates_ignored: number;
  reordered_events: number;
  retrying: number;
  dead_letter_count: number;
  reconciled_count: number;
  boundary_checks_passed: number;
  boundary_violations: number;
  supported_schema_versions: string[];
  replay_window_seconds: number;
  recent_events: IntegrationEventRecord[];
  dead_letter_queue: IntegrationEventRecord[];
  recent_boundary_checks: BoundaryCheckResult[];
}

const ENDPOINT_BASE = `${API_BASE}/api/v1/integration-design`;

export const IntegrationDesignView: React.FC = () => {
  const [summary, setSummary] = useState<IntegrationSummary | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [eventType, setEventType] = useState<string>("donation.submitted");
  const [seqNum, setSeqNum] = useState<number>(1);
  const [simulateFailure, setSimulateFailure] = useState<boolean>(false);

  const loadSummary = useCallback(async () => {
    try {
      setError(null);
      const res = await fetch(`${ENDPOINT_BASE}/summary`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: IntegrationSummary = await res.json();
      setSummary(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load integration design telemetry");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSummary();
  }, [loadSummary]);

  const sendSignedEvent = async () => {
    try {
      setFeedback(null);
      const signRes = await fetch(`${ENDPOINT_BASE}/sign`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_system: "movingon",
          target_system: "harborlight",
          organization_id: "org-harborlight-pilot",
          event_type: eventType,
          schema_version: "1.0",
          sequence_number: seqNum,
          payload: { donation_ref: `DON-${seqNum}`, item_count: 3 },
        }),
      });
      if (!signRes.ok) throw new Error(`Sign failed: HTTP ${signRes.status}`);
      const signed = await signRes.json();

      const ingestRes = await fetch(`${ENDPOINT_BASE}/events/ingest`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...signed,
          simulate_failure: simulateFailure,
          failure_reason: simulateFailure ? "Simulated downstream timeout" : undefined,
        }),
      });
      if (!ingestRes.ok) throw new Error(`Ingest failed: HTTP ${ingestRes.status}`);
      const result = await ingestRes.json();
      setSeqNum((n) => n + 1);
      setFeedback(`Event ${signed.event_id} -> status: ${result.status}`);
      await loadSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send signed event");
    }
  };

  const reconcileDlq = async (eventId: string, action: "replay" | "mark_resolved") => {
    try {
      const res = await fetch(`${ENDPOINT_BASE}/dlq/${eventId}/reconcile`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          operator: "ops-admin",
          action,
          notes: `Manual ${action} from Integration Design dashboard`,
        }),
      });
      if (!res.ok) throw new Error(`Reconcile failed: HTTP ${res.status}`);
      setFeedback(`Reconciled ${eventId} via ${action}`);
      await loadSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reconciliation failed");
    }
  };

  const runBoundaryCheck = async () => {
    try {
      const res = await fetch(`${ENDPOINT_BASE}/boundary/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_system: "movingon",
          target_system: "harborlight",
          source_db_credential_id: "cred-movingon-pg-isolated",
          target_db_credential_id: "cred-harborlight-pg-isolated",
          direct_db_mutation_attempted: false,
          transport_mode: "signed_http_event",
        }),
      });
      if (!res.ok) throw new Error(`Boundary check failed: HTTP ${res.status}`);
      const data: BoundaryCheckResult = await res.json();
      setFeedback(`Boundary check ${data.check_id}: ${data.isolated ? "ISOLATED" : "VIOLATION"}`);
      await loadSummary();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Boundary check failed");
    }
  };

  if (loading) {
    return <div style={{ padding: 24, color: "#b8b0a7" }}>Loading Integration Design engine...</div>;
  }

  return (
    <div style={{ padding: 24, display: "flex", flexDirection: "column", gap: 20 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 20, fontWeight: 700 }}>
            PR 1.15 — Integration Design (Signed Events, DLQ &amp; Isolation)
          </h2>
          <p style={{ margin: "4px 0 0", fontSize: 13, color: "#9c948b" }}>
            HMAC-SHA256 signed versioned events, replay protection, idempotency, retry/DLQ reconciliation, and MovingOn ↔ Harborlight store isolation.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            onClick={runBoundaryCheck}
            style={{
              padding: "8px 14px",
              borderRadius: 8,
              border: "1px solid #443d37",
              background: "#282320",
              color: "#f7f5f2",
              cursor: "pointer",
              fontWeight: 600,
              fontSize: 12.5,
            }}
          >
            Verify Boundary Isolation
          </button>
          <button
            onClick={loadSummary}
            style={{
              padding: "8px 14px",
              borderRadius: 8,
              border: "1px solid #8c6d46",
              background: "#b07d56",
              color: "#11100f",
              cursor: "pointer",
              fontWeight: 700,
              fontSize: 12.5,
            }}
          >
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div style={{ padding: 12, borderRadius: 8, background: "rgba(185, 28, 28, 0.14)", border: "1px solid rgba(185, 28, 28, 0.35)", color: "#fca5a5", fontSize: 13 }}>
          {error}
        </div>
      )}
      {feedback && (
        <div style={{ padding: 12, borderRadius: 8, background: "rgba(176, 125, 86, 0.14)", border: "1px solid rgba(176, 125, 86, 0.35)", color: "#e6c3a5", fontSize: 13 }}>
          {feedback}
        </div>
      )}

      {summary && (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 12 }}>
            {[
              ["Processed", summary.processed, "Verified & applied"],
              ["Duplicates Ignored", summary.duplicates_ignored, "Idempotent suppression"],
              ["Reordered", summary.reordered_events, "Out-of-order detected"],
              ["Dead-Letter Queue", summary.dead_letter_count, "Awaiting reconciliation"],
              ["Boundary Passed", summary.boundary_checks_passed, `Violations: ${summary.boundary_violations}`],
            ].map(([label, value, sub]) => (
              <div
                key={String(label)}
                style={{
                  padding: 16,
                  borderRadius: 10,
                  background: "#1b1917",
                  border: "1px solid #2e2925",
                }}
              >
                <div style={{ fontSize: 11.5, textTransform: "uppercase", color: "#9c948b", letterSpacing: "0.05em" }}>
                  {label}
                </div>
                <div style={{ fontSize: 26, fontWeight: 700, marginTop: 6 }}>{value}</div>
                <div style={{ fontSize: 12, color: "#857d75", marginTop: 4 }}>{sub}</div>
              </div>
            ))}
          </div>

          <div style={{ padding: 16, borderRadius: 10, background: "#1b1917", border: "1px solid #2e2925" }}>
            <h3 style={{ margin: "0 0 12px", fontSize: 14, fontWeight: 700 }}>Dispatch Signed Integration Event</h3>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
              <input
                value={eventType}
                onChange={(e) => setEventType(e.target.value)}
                placeholder="event_type"
                style={{ padding: "7px 10px", borderRadius: 6, border: "1px solid #3a332d", background: "#11100f", color: "#f7f5f2", fontSize: 13 }}
              />
              <input
                type="number"
                min={1}
                value={seqNum}
                onChange={(e) => setSeqNum(Number(e.target.value) || 1)}
                style={{ width: 84, padding: "7px 10px", borderRadius: 6, border: "1px solid #3a332d", background: "#11100f", color: "#f7f5f2", fontSize: 13 }}
              />
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 13, color: "#d6cfc7" }}>
                <input
                  type="checkbox"
                  checked={simulateFailure}
                  onChange={(e) => setSimulateFailure(e.target.checked)}
                />
                Simulate failure (retry/DLQ)
              </label>
              <button
                onClick={sendSignedEvent}
                style={{
                  padding: "7px 14px",
                  borderRadius: 6,
                  border: "none",
                  background: "#b07d56",
                  color: "#11100f",
                  fontWeight: 700,
                  fontSize: 13,
                  cursor: "pointer",
                }}
              >
                Sign &amp; Ingest Event
              </button>
            </div>
          </div>

          <div style={{ padding: 16, borderRadius: 10, background: "#1b1917", border: "1px solid #2e2925" }}>
            <h3 style={{ margin: "0 0 10px", fontSize: 14, fontWeight: 700 }}>
              Dead-Letter Queue &amp; Manual Reconciliation ({summary.dead_letter_queue.length})
            </h3>
            {summary.dead_letter_queue.length === 0 ? (
              <div style={{ fontSize: 13, color: "#857d75" }}>No dead-letter events awaiting reconciliation.</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {summary.dead_letter_queue.map((ev) => (
                  <div
                    key={ev.event_id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      padding: 10,
                      borderRadius: 8,
                      background: "#11100f",
                      border: "1px solid #2e2925",
                      gap: 10,
                    }}
                  >
                    <div style={{ fontSize: 13 }}>
                      <strong>{ev.event_id}</strong> · {ev.event_type} (v{ev.schema_version}) · attempts {ev.attempts}/{ev.max_retries}
                      {ev.last_error ? ` · ${ev.last_error}` : ""}
                    </div>
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        onClick={() => reconcileDlq(ev.event_id, "replay")}
                        style={{ padding: "5px 10px", borderRadius: 6, border: "none", background: "#b07d56", color: "#11100f", fontWeight: 700, fontSize: 12, cursor: "pointer" }}
                      >
                        Replay
                      </button>
                      <button
                        onClick={() => reconcileDlq(ev.event_id, "mark_resolved")}
                        style={{ padding: "5px 10px", borderRadius: 6, border: "1px solid #443d37", background: "#282320", color: "#f7f5f2", fontSize: 12, cursor: "pointer" }}
                      >
                        Mark Resolved
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
};
