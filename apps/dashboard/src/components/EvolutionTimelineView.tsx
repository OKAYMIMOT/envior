import { GitCommit } from "lucide-react";
import type { AuditEvent } from "../api/client";

export function EvolutionTimelineView({ events }: { events: AuditEvent[] }) {
  return (
    <div className="card" style={{ padding: 20 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
        <GitCommit size={18} />
        <h2 style={{ margin: 0 }}>Project Evolution Timeline</h2>
      </div>
      {events.length === 0 ? (
        <div style={{ opacity: 0.65, fontSize: 13 }}>No audit or evolution events recorded yet.</div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {events.slice(0, 40).map((ev) => (
            <div
              key={ev.id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "10px 14px",
                borderRadius: 8,
                border: "1px solid var(--border-subtle)",
                fontSize: 13,
              }}
            >
              <div>
                <strong>{ev.action}</strong>{" "}
                <span style={{ opacity: 0.7 }}>
                  ({ev.resource_type}: <code>{ev.resource_id.slice(0, 8)}</code>)
                </span>
              </div>
              <span style={{ fontSize: 11.5, opacity: 0.6 }}>{ev.created_at}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
