import { useEffect, useState } from "react";
import { GitBranch, RefreshCw, Search } from "lucide-react";

interface RepoItem {
  id: string;
  name: string;
  source_url: string;
  commit_sha: string;
  license: string;
  status: string;
}

export function SoftwareGalaxyView() {
  const [repos, setRepos] = useState<RepoItem[]>([]);
  const [selected, setSelected] = useState<RepoItem | null>(null);
  const [dna, setDna] = useState<Record<string, unknown> | null>(null);
  const [query, setQuery] = useState("");
  const [zoom, setZoom] = useState(1);

  async function load() {
    try {
      const res = await fetch("/api/v1/repositories?limit=100");
      if (res.ok) {
        const data = await res.json();
        setRepos(data);
        if (data.length && !selected) setSelected(data[0]);
      }
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    void load();
  }, []);

  useEffect(() => {
    if (!selected) return;
    fetch(`/api/v1/software-dna/${selected.id}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setDna(d?.dna || null))
      .catch(() => setDna(null));
  }, [selected?.id]);

  const filtered = repos.filter((r) => r.name.toLowerCase().includes(query.toLowerCase()));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ padding: 18, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <h2 style={{ margin: "0 0 4px 0" }}>Software Galaxy &amp; DNA Explorer</h2>
          <p style={{ margin: 0, fontSize: 12.5, opacity: 0.72 }}>
            Interactive ecosystem map of {repos.length} indexed repositories. Select any node to inspect its Software DNA.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, border: "1px solid var(--border-subtle)", borderRadius: 8, padding: "4px 10px" }}>
            <Search size={13} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter nodes..."
              style={{ background: "transparent", border: "none", outline: "none", color: "var(--text-primary)", fontSize: 12.5, width: 140 }}
            />
          </div>
          <button className="btn-secondary" onClick={() => setZoom((z) => Math.max(0.6, +(z - 0.15).toFixed(2)))}>-</button>
          <button className="btn-secondary" onClick={() => setZoom((z) => Math.min(1.6, +(z + 0.15).toFixed(2)))}>+</button>
          <button className="btn-secondary" onClick={() => void load()}><RefreshCw size={13} /></button>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr", gap: 16 }}>
        <div className="card" style={{ padding: 12, overflow: "hidden", minHeight: 420, background: "#0b0c0e" }}>
          <svg width="100%" height="400" viewBox="0 0 600 400" style={{ transform: `scale(${zoom})`, transition: "transform 0.2s ease" }}>
            <circle cx="300" cy="200" r="28" fill="#d97706" />
            <text x="300" y="204" textAnchor="middle" fill="#fff" fontSize="11" fontWeight="700">ENVIOR</text>
            {filtered.slice(0, 24).map((r, idx) => {
              const angle = (idx / Math.max(filtered.slice(0, 24).length, 1)) * Math.PI * 2;
              const radius = idx % 2 === 0 ? 125 : 175;
              const cx = 300 + Math.cos(angle) * radius;
              const cy = 200 + Math.sin(angle) * radius;
              const isSel = selected?.id === r.id;
              const color = r.status === "ANALYZED" ? "#06b6d4" : "#6b7280";
              return (
                <g key={r.id} style={{ cursor: "pointer" }} onClick={() => setSelected(r)}>
                  <line x1="300" y1="200" x2={cx} y2={cy} stroke="rgba(255,255,255,0.12)" strokeWidth="1" />
                  <circle cx={cx} cy={cy} r={isSel ? 14 : 9} fill={color} stroke={isSel ? "#fff" : "none"} strokeWidth="2" />
                  <text x={cx} y={cy + 20} textAnchor="middle" fill="#cbd5e1" fontSize="9">
                    {r.name.slice(0, 14)}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>

        <div className="card" style={{ padding: 18, overflowY: "auto", maxHeight: 440 }}>
          {selected ? (
            <>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
                <GitBranch size={16} />
                <h3 style={{ margin: 0 }}>{selected.name}</h3>
              </div>
              <div style={{ fontSize: 12, opacity: 0.75, marginBottom: 10 }}>
                Status: <b>{selected.status}</b> · License: <b>{selected.license}</b> · SHA: <code>{selected.commit_sha.slice(0, 7)}</code>
              </div>
              <pre style={{ margin: 0, padding: 12, borderRadius: 8, background: "#0b0c0e", color: "#e2e8f0", fontSize: 11.5, overflowX: "auto", whiteSpace: "pre-wrap" }}>
                {dna ? JSON.stringify(dna, null, 2).slice(0, 2200) : "No Software DNA persisted yet for this node."}
              </pre>
            </>
          ) : (
            <div style={{ opacity: 0.6 }}>Select a repository node to inspect its Software DNA.</div>
          )}
        </div>
      </div>
    </div>
  );
}
