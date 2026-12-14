import { useEffect, useState } from "react";
import { CheckCircle2, Search, ShieldAlert } from "lucide-react";

interface CapabilityItem {
  id: string;
  name: string;
  level: string;
  summary: string;
  maturity: string;
  quarantined: boolean;
  source?: { repository?: string; license?: string; commit?: string };
  scorecard?: { overall_score?: number; reuse_allowed?: boolean };
}

export function IntelligenceLibraryView() {
  const [caps, setCaps] = useState<CapabilityItem[]>([]);
  const [query, setQuery] = useState("");
  const [maturityFilter, setMaturityFilter] = useState("ALL");

  async function load() {
    const merged: CapabilityItem[] = [];
    const seen = new Set<string>();
    const addItems = (list: CapabilityItem[]) => {
      for (const item of list) {
        const key = (item.id || item.name || "").toLowerCase();
        if (!key || seen.has(key)) continue;
        seen.add(key);
        merged.push(item);
      }
    };
    try {
      const res = await fetch("/api/v1/capabilities");
      if (res.ok) addItems(await res.json());
    } catch {
      // ignore control plane offline
    }
    try {
      const localRes = await fetch("http://127.0.0.1:8787/catalog/capabilities");
      if (localRes.ok) addItems(await localRes.json());
    } catch {
      // ignore local bridge offline
    }
    setCaps(merged);
  }

  useEffect(() => {
    void load();
  }, []);

  const filtered = caps.filter((c) => {
    const matchesQ =
      c.name.toLowerCase().includes(query.toLowerCase()) ||
      c.summary.toLowerCase().includes(query.toLowerCase());
    const matchesM = maturityFilter === "ALL" || c.maturity === maturityFilter;
    return matchesQ && matchesM;
  });

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ padding: 18, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h2 style={{ margin: "0 0 4px 0" }}>Intelligence Library</h2>
          <p style={{ margin: 0, fontSize: 12.5, opacity: 0.72 }}>
            {caps.length} reusable capabilities with provenance, license, and maturity scorecards.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, border: "1px solid var(--border-subtle)", borderRadius: 8, padding: "6px 10px" }}>
            <Search size={14} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search capabilities..."
              style={{ background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 13 }}
            />
          </div>
          <select
            value={maturityFilter}
            onChange={(e) => setMaturityFilter(e.target.value)}
            style={{ padding: "6px 10px", borderRadius: 8, border: "1px solid var(--border-subtle)", background: "var(--bg-surface)", color: "var(--text-primary)" }}
          >
            <option value="ALL">All Maturity</option>
            <option value="L3">L3 Verified</option>
            <option value="L2">L2</option>
            <option value="L1">L1</option>
          </select>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(290px, 1fr))", gap: 14 }}>
        {filtered.map((c) => (
          <div key={c.id} className="card" style={{ padding: 16, display: "flex", flexDirection: "column", gap: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong style={{ fontSize: 14 }}>{c.name}</strong>
              <span style={{ fontSize: 11, padding: "2px 8px", borderRadius: 999, background: c.maturity === "L3" ? "rgba(16,185,129,0.15)" : "rgba(217,119,6,0.15)", fontWeight: 700 }}>
                {c.maturity}
              </span>
            </div>
            <div style={{ fontSize: 12.5, opacity: 0.78 }}>{c.summary}</div>
            <div style={{ fontSize: 11.5, opacity: 0.65, display: "flex", justifyContent: "space-between", marginTop: "auto", paddingTop: 6 }}>
              <span>License: {c.source?.license || "unknown"}</span>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                {c.scorecard?.reuse_allowed ? <CheckCircle2 size={12} color="#10b981" /> : <ShieldAlert size={12} color="#d97706" />}
                Score: {c.scorecard?.overall_score ?? 0}
              </span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
