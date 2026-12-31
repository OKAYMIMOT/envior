import { useState } from "react";
import { Cpu, Globe, Library, Server } from "lucide-react";
import { AssemblyFloorView } from "./AssemblyFloorView";
import { IntelligenceLibraryView } from "./IntelligenceLibraryView";
import { ModelObservatoryView } from "./ModelObservatoryView";
import { SoftwareGalaxyView } from "./SoftwareGalaxyView";

export type KnowledgeTab = "catalog" | "galaxy" | "assembly" | "models";

export function KnowledgeHubView({ initialTab = "catalog" }: { initialTab?: KnowledgeTab }) {
  const [tab, setTab] = useState<KnowledgeTab>(initialTab);

  const tabs: { id: KnowledgeTab; label: string; icon: typeof Library }[] = [
    { id: "catalog", label: "Capabilities Catalog", icon: Library },
    { id: "galaxy", label: "Software Galaxy", icon: Globe },
    { id: "assembly", label: "Assembly Floor", icon: Cpu },
    { id: "models", label: "Model Observatory", icon: Server },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card" style={{ padding: "10px 14px", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        {tabs.map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              className={`btn btn-sm ${active ? "btn-primary" : ""}`}
              onClick={() => setTab(t.id)}
              style={{ display: "inline-flex", alignItems: "center", gap: 6 }}
            >
              <Icon size={14} /> {t.label}
            </button>
          );
        })}
      </div>

      {tab === "catalog" && <IntelligenceLibraryView />}
      {tab === "galaxy" && <SoftwareGalaxyView />}
      {tab === "assembly" && <AssemblyFloorView />}
      {tab === "models" && <ModelObservatoryView />}
    </div>
  );
}
