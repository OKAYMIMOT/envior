import { useCallback, useEffect, useState } from "react";
import { Building2, Layers, RefreshCw, ShieldCheck, Users } from "lucide-react";
import { API_BASE } from "../api/client";

interface OrgSummary {
  org_id: string;
  slug: string;
  name: string;
  status: string;
  config_version: number;
  active_modules: string[];
}

interface ModuleSummary {
  module_key: string;
  display_name: string;
  description: string;
  dependencies: string[];
  required_permissions: string[];
  core: boolean;
}

interface PlatformSnapshot {
  organizations: OrgSummary[];
  users_count: number;
  active_memberships_count: number;
  registered_modules: ModuleSummary[];
}

export function PlatformArchitectureView() {
  const [snapshot, setSnapshot] = useState<PlatformSnapshot | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [newOrgSlug, setNewOrgSlug] = useState("");
  const [newOrgName, setNewOrgName] = useState("");
  const [creating, setCreating] = useState(false);

  const loadSnapshot = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/platform-architecture/snapshot`);
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data: PlatformSnapshot = await res.json();
      setSnapshot(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load platform snapshot.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot]);

  const handleProvisionOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newOrgSlug.trim() || !newOrgName.trim()) return;
    setCreating(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/platform-architecture/organizations`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          slug: newOrgSlug.trim(),
          name: newOrgName.trim(),
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `HTTP ${res.status}`);
      }
      setNewOrgSlug("");
      setNewOrgName("");
      await loadSnapshot();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to provision organization.");
    } finally {
      setCreating(false);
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
          gap: 12,
        }}
      >
        <div>
          <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700 }}>
            Reusable Platform Architecture (PR 1.3)
          </h2>
          <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--text-secondary)" }}>
            Multi-organization provisioning, global identity & memberships, versioned configuration,
            and server-side module registry.
          </p>
        </div>
        <button
          type="button"
          className="btn-secondary"
          onClick={() => void loadSnapshot()}
          disabled={loading}
          style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
        >
          <RefreshCw size={14} />
          Refresh
        </button>
      </div>

      {error && (
        <div
          style={{
            padding: "10px 14px",
            borderRadius: 8,
            border: "1px solid rgba(244,63,94,0.35)",
            background: "rgba(244,63,94,0.08)",
            color: "#f43f5e",
            fontSize: 13,
          }}
        >
          {error}
        </div>
      )}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
          gap: 14,
        }}
      >
        <div className="panel" style={{ padding: 16 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, color: "var(--text-secondary)" }}>
            <Building2 size={14} /> Organizations
          </div>
          <div style={{ fontSize: 26, fontWeight: 700, marginTop: 6 }}>
            {snapshot ? snapshot.organizations.length : "—"}
          </div>
        </div>
        <div className="panel" style={{ padding: 16 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, color: "var(--text-secondary)" }}>
            <Users size={14} /> Global Users / Memberships
          </div>
          <div style={{ fontSize: 26, fontWeight: 700, marginTop: 6 }}>
            {snapshot ? `${snapshot.users_count} / ${snapshot.active_memberships_count}` : "—"}
          </div>
        </div>
        <div className="panel" style={{ padding: 16 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, color: "var(--text-secondary)" }}>
            <Layers size={14} /> Registered Modules
          </div>
          <div style={{ fontSize: 26, fontWeight: 700, marginTop: 6 }}>
            {snapshot ? snapshot.registered_modules.length : "—"}
          </div>
        </div>
      </div>

      <form
        onSubmit={(e) => void handleProvisionOrg(e)}
        className="panel"
        style={{ padding: 16, display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}
      >
        <strong style={{ fontSize: 13, marginRight: 6 }}>Provision Organization (No Code Fork):</strong>
        <input
          type="text"
          placeholder="slug (e.g. metro-relief)"
          value={newOrgSlug}
          onChange={(e) => setNewOrgSlug(e.target.value)}
          style={{ padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border-subtle)" }}
        />
        <input
          type="text"
          placeholder="Organization Name"
          value={newOrgName}
          onChange={(e) => setNewOrgName(e.target.value)}
          style={{ padding: "6px 10px", borderRadius: 6, border: "1px solid var(--border-subtle)", minWidth: 220 }}
        />
        <button type="submit" className="btn-primary" disabled={creating}>
          {creating ? "Provisioning..." : "Provision"}
        </button>
      </form>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 16 }}>
        <div className="panel" style={{ padding: 16 }}>
          <h3 style={{ margin: "0 0 12px", fontSize: 14, display: "flex", alignItems: "center", gap: 8 }}>
            <Building2 size={15} /> Provisioned Organizations
          </h3>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {snapshot?.organizations.map((org) => (
              <div
                key={org.org_id}
                style={{
                  padding: "10px 12px",
                  borderRadius: 8,
                  border: "1px solid var(--border-subtle)",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 10,
                }}
              >
                <div>
                  <div style={{ fontWeight: 600, fontSize: 13.5 }}>{org.name}</div>
                  <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                    {org.slug} · cfg v{org.config_version} · {org.active_modules.join(", ")}
                  </div>
                </div>
                <span className="pill">{org.status}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="panel" style={{ padding: 16 }}>
          <h3 style={{ margin: "0 0 12px", fontSize: 14, display: "flex", alignItems: "center", gap: 8 }}>
            <ShieldCheck size={15} /> Module Registry & Permissions
          </h3>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {snapshot?.registered_modules.map((mod) => (
              <div
                key={mod.module_key}
                style={{
                  padding: "10px 12px",
                  borderRadius: 8,
                  border: "1px solid var(--border-subtle)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 13.5 }}>{mod.display_name}</strong>
                  <span className="pill">{mod.core ? "core" : "optional"}</span>
                </div>
                <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
                  {mod.description}
                </div>
                <div style={{ fontSize: 11.5, color: "var(--text-muted)", marginTop: 4 }}>
                  Deps: {mod.dependencies.length ? mod.dependencies.join(", ") : "none"} · Perms:{" "}
                  {mod.required_permissions.join(", ")}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
