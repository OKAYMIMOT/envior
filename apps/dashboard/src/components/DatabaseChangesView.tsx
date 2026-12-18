import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Database, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { API_BASE } from "../api/client";

interface MigrationItem {
  version: string;
  name: string;
  checksum: string;
  transactional: boolean;
  uses_concurrent_index: boolean;
  has_lock_timeout: boolean;
  rollback_safety: string;
  dialect_verification: string;
  applied_at: string;
  warnings: string[];
}

interface TableItem {
  table_name: string;
  tenant_scoped: boolean;
  has_organization_id: boolean;
  rls_enabled: boolean;
  rls_forced: boolean;
  foreign_keys: string[];
  indexes: string[];
  unique_constraints: string[];
  check_constraints: string[];
  dialect_verification: string;
  compliant: boolean;
  violations: string[];
}

interface SummaryData {
  pr: string;
  title: string;
  total_migrations: number;
  postgres_verified_migrations: number;
  sqlite_only_migrations: number;
  migrations_with_warnings: number;
  total_tables: number;
  compliant_tables: number;
  tenant_tables: number;
  forced_rls_tables: number;
  runtime_ddl_scans: number;
  runtime_ddl_violations: number;
  latest_role_evaluation: {
    role_name: string;
    grants: string[];
    compliant: boolean;
    violations: string[];
  } | null;
}

interface DDLScanResult {
  file_path: string;
  clean: boolean;
  violation_count: number;
  violations: Array<{ line_number: number; pattern: string; snippet: string }>;
}

const ENDPOINT_BASE = `${API_BASE}/api/v1/database-changes`;

export function DatabaseChangesView() {
  const [summary, setSummary] = useState<SummaryData | null>(null);
  const [migrations, setMigrations] = useState<MigrationItem[]>([]);
  const [tables, setTables] = useState<TableItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [scanPath, setScanPath] = useState("apps/control-plane/app/handlers.py");
  const [scanCode, setScanCode] = useState("def list_items(db):\n    return db.execute('SELECT id FROM items').fetchall()");
  const [scanResult, setScanResult] = useState<DDLScanResult | null>(null);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [sRes, mRes, tRes] = await Promise.all([
        fetch(`${ENDPOINT_BASE}/summary`),
        fetch(`${ENDPOINT_BASE}/migrations`),
        fetch(`${ENDPOINT_BASE}/tables`),
      ]);
      if (!sRes.ok || !mRes.ok || !tRes.ok) {
        throw new Error("Failed to load database governance telemetry.");
      }
      const [sJson, mJson, tJson] = await Promise.all([sRes.json(), mRes.json(), tRes.json()]);
      setSummary(sJson);
      setMigrations(mJson.migrations ?? []);
      setTables(tJson.tables ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const handleVerifyPostgres = async (version: string) => {
    try {
      const res = await fetch(`${ENDPOINT_BASE}/migrations/${encodeURIComponent(version)}/verify-postgres`, {
        method: "POST",
      });
      if (!res.ok) throw new Error("Failed to verify migration on PostgreSQL");
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verification failed");
    }
  };

  const handleRunDDLScan = async (ev: React.FormEvent) => {
    ev.preventDefault();
    try {
      const res = await fetch(`${ENDPOINT_BASE}/scan-runtime-ddl`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file_path: scanPath, source_code: scanCode }),
      });
      if (!res.ok) throw new Error("Runtime DDL scan failed");
      const data: DDLScanResult = await res.json();
      setScanResult(data);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scan failed");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "20px", padding: "8px 0" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px" }}>
        <div>
          <h2 style={{ margin: 0, fontSize: "20px", display: "flex", alignItems: "center", gap: "8px" }}>
            <Database size={20} />
            Database Changes Governance (PR 1.14)
          </h2>
          <p style={{ margin: "4px 0 0", opacity: 0.75, fontSize: "13px" }}>
            Controlled versioned migrations, zero runtime DDL, restricted runtime roles, forced PostgreSQL RLS, and SQLite/PostgreSQL parity.
          </p>
        </div>
        <button type="button" onClick={() => void loadData()} disabled={loading} style={{ display: "inline-flex", alignItems: "center", gap: "6px", padding: "8px 12px", borderRadius: "8px", cursor: "pointer" }}>
          <RefreshCw size={14} />
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error && (
        <div role="alert" style={{ padding: "12px", borderRadius: "8px", background: "rgba(220,38,38,0.12)", border: "1px solid rgba(220,38,38,0.35)", fontSize: "13px" }}>
          {error}
        </div>
      )}

      {summary && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: "12px" }}>
          <div style={{ padding: "14px", borderRadius: "10px", border: "1px solid rgba(128,128,128,0.25)" }}>
            <div style={{ fontSize: "12px", opacity: 0.7 }}>Versioned Migrations</div>
            <div style={{ fontSize: "24px", fontWeight: 700, marginTop: "4px" }}>{summary.total_migrations}</div>
            <div style={{ fontSize: "12px", opacity: 0.75 }}>
              {summary.postgres_verified_migrations} Postgres-verified · {summary.sqlite_only_migrations} SQLite-only
            </div>
          </div>
          <div style={{ padding: "14px", borderRadius: "10px", border: "1px solid rgba(128,128,128,0.25)" }}>
            <div style={{ fontSize: "12px", opacity: 0.7 }}>Forced RLS Tenant Tables</div>
            <div style={{ fontSize: "24px", fontWeight: 700, marginTop: "4px" }}>
              {summary.forced_rls_tables} / {summary.tenant_tables}
            </div>
            <div style={{ fontSize: "12px", opacity: 0.75 }}>
              {summary.compliant_tables} / {summary.total_tables} tables compliant
            </div>
          </div>
          <div style={{ padding: "14px", borderRadius: "10px", border: "1px solid rgba(128,128,128,0.25)" }}>
            <div style={{ fontSize: "12px", opacity: 0.7 }}>Runtime DB Role</div>
            <div style={{ fontSize: "18px", fontWeight: 700, marginTop: "6px", display: "flex", alignItems: "center", gap: "6px" }}>
              {summary.latest_role_evaluation?.compliant ? <ShieldCheck size={18} /> : <ShieldAlert size={18} />}
              {summary.latest_role_evaluation?.role_name ?? "Unchecked"}
            </div>
            <div style={{ fontSize: "12px", opacity: 0.75 }}>
              {summary.latest_role_evaluation?.compliant ? "Least-privilege DML only" : "Policy violations detected"}
            </div>
          </div>
          <div style={{ padding: "14px", borderRadius: "10px", border: "1px solid rgba(128,128,128,0.25)" }}>
            <div style={{ fontSize: "12px", opacity: 0.7 }}>Runtime DDL Guard</div>
            <div style={{ fontSize: "24px", fontWeight: 700, marginTop: "4px" }}>{summary.runtime_ddl_violations}</div>
            <div style={{ fontSize: "12px", opacity: 0.75 }}>
              Violations across {summary.runtime_ddl_scans} handler scans
            </div>
          </div>
        </div>
      )}

      <section style={{ padding: "16px", borderRadius: "10px", border: "1px solid rgba(128,128,128,0.25)" }}>
        <h3 style={{ margin: "0 0 12px", fontSize: "15px" }}>Controlled Versioned Migrations</h3>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "1px solid rgba(128,128,128,0.25)" }}>
                <th style={{ padding: "8px" }}>Version</th>
                <th style={{ padding: "8px" }}>Name</th>
                <th style={{ padding: "8px" }}>Rollback</th>
                <th style={{ padding: "8px" }}>Dialect Verification</th>
                <th style={{ padding: "8px" }}>Warnings</th>
                <th style={{ padding: "8px" }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {migrations.map((m) => (
                <tr key={m.version} style={{ borderBottom: "1px solid rgba(128,128,128,0.15)" }}>
                  <td style={{ padding: "8px", fontFamily: "monospace" }}>{m.version}</td>
                  <td style={{ padding: "8px" }}>{m.name}</td>
                  <td style={{ padding: "8px" }}>{m.rollback_safety}</td>
                  <td style={{ padding: "8px" }}>
                    {m.dialect_verification === "postgres_verified" ? (
                      <span style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
                        <CheckCircle2 size={14} /> postgres_verified
                      </span>
                    ) : (
                      <span style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
                        <AlertTriangle size={14} /> {m.dialect_verification}
                      </span>
                    )}
                  </td>
                  <td style={{ padding: "8px", maxWidth: "320px" }}>
                    {m.warnings.length === 0 ? "None" : m.warnings.join(" | ")}
                  </td>
                  <td style={{ padding: "8px" }}>
                    {m.dialect_verification !== "postgres_verified" && (
                      <button type="button" onClick={() => void handleVerifyPostgres(m.version)} style={{ padding: "4px 8px", borderRadius: "6px", fontSize: "12px", cursor: "pointer" }}>
                        Mark Postgres Verified
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section style={{ padding: "16px", borderRadius: "10px", border: "1px solid rgba(128,128,128,0.25)" }}>
        <h3 style={{ margin: "0 0 12px", fontSize: "15px" }}>Table Constraints &amp; Forced RLS Inventory</h3>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
            <thead>
              <tr style={{ textAlign: "left", borderBottom: "1px solid rgba(128,128,128,0.25)" }}>
                <th style={{ padding: "8px" }}>Table</th>
                <th style={{ padding: "8px" }}>Tenant Scoped</th>
                <th style={{ padding: "8px" }}>Forced RLS</th>
                <th style={{ padding: "8px" }}>FKs / Indexes / Checks</th>
                <th style={{ padding: "8px" }}>Status</th>
              </tr>
            </thead>
            <tbody>
              {tables.map((t) => (
                <tr key={t.table_name} style={{ borderBottom: "1px solid rgba(128,128,128,0.15)" }}>
                  <td style={{ padding: "8px", fontFamily: "monospace" }}>{t.table_name}</td>
                  <td style={{ padding: "8px" }}>{t.tenant_scoped ? "Yes (org_id)" : "Global"}</td>
                  <td style={{ padding: "8px" }}>{t.rls_enabled && t.rls_forced ? "Forced" : t.tenant_scoped ? "Missing" : "N/A"}</td>
                  <td style={{ padding: "8px" }}>
                    {t.foreign_keys.length} FK · {t.indexes.length} IDX · {t.check_constraints.length} CHK
                  </td>
                  <td style={{ padding: "8px" }}>{t.compliant ? "Compliant" : t.violations.join(" | ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section style={{ padding: "16px", borderRadius: "10px", border: "1px solid rgba(128,128,128,0.25)" }}>
        <h3 style={{ margin: "0 0 8px", fontSize: "15px" }}>Runtime DDL Guard Scanner</h3>
        <form onSubmit={handleRunDDLScan} style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
          <input
            type="text"
            value={scanPath}
            onChange={(e) => setScanPath(e.target.value)}
            aria-label="Handler file path"
            style={{ padding: "8px", borderRadius: "6px", border: "1px solid rgba(128,128,128,0.35)" }}
          />
          <textarea
            rows={4}
            value={scanCode}
            onChange={(e) => setScanCode(e.target.value)}
            aria-label="Handler source code"
            style={{ padding: "8px", borderRadius: "6px", border: "1px solid rgba(128,128,128,0.35)", fontFamily: "monospace", fontSize: "12px" }}
          />
          <div>
            <button type="submit" style={{ padding: "8px 14px", borderRadius: "8px", cursor: "pointer" }}>
              Scan Handler for Runtime DDL
            </button>
          </div>
        </form>
        {scanResult && (
          <div style={{ marginTop: "10px", fontSize: "13px" }}>
            <strong>{scanResult.clean ? "Clean — no runtime DDL detected." : `${scanResult.violation_count} runtime DDL violation(s) detected:`}</strong>
            {!scanResult.clean && (
              <ul style={{ margin: "6px 0 0", paddingLeft: "18px" }}>
                {scanResult.violations.map((v, idx) => (
                  <li key={`${v.line_number}-${idx}`}>
                    Line {v.line_number} [{v.pattern}]: <code>{v.snippet}</code>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
