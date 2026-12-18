import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, History, Package, Plus, RefreshCw, ShieldCheck } from "lucide-react";
import { API_BASE } from "../api/client";

interface Rule {
  rule_id: string;
  title: string;
  statement: string;
  invariant: string;
  enforcement: string;
}

interface DonationItem {
  item_id: string;
  organization_id: string;
  source_system: string;
  item_name: string;
  category: string;
  stage: string;
  submitted_qty: number;
  collected_qty: number;
  received_qty: number;
  accepted_qty: number;
  rejected_qty: number;
  damaged_qty: number;
  transferred_qty: number;
  distributed_qty: number;
  available_inventory_qty: number;
  uninspected_received_qty: number;
  history_count: number;
}

interface HistoryEvent {
  event_id: string;
  event_type: string;
  stage: string;
  actor: string;
  timestamp: string;
  quantity: number;
  available_inventory_after: number;
  notes: string;
  rule_checked: string;
}

interface Summary {
  pr: string;
  title: string;
  rules_count: number;
  total_items: number;
  total_submitted_qty: number;
  total_collected_qty: number;
  total_received_qty: number;
  total_accepted_qty: number;
  total_available_inventory_qty: number;
  total_rejected_qty: number;
  total_damaged_qty: number;
  total_transferred_qty: number;
  total_distributed_qty: number;
  violations_blocked: number;
}

const ENDPOINT_BASE = `${API_BASE}/api/v1/donation-inventory-rules`;

export function DonationInventoryRulesView() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [rules, setRules] = useState<Rule[]>([]);
  const [items, setItems] = useState<DonationItem[]>([]);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [history, setHistory] = useState<HistoryEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Create form state
  const [itemName, setItemName] = useState("");
  const [category, setCategory] = useState("clothing");
  const [submittedQty, setSubmittedQty] = useState(10);
  const [submitting, setSubmitting] = useState(false);

  async function loadAll() {
    setLoading(true);
    setError(null);
    try {
      const [sumRes, rulesRes, itemsRes] = await Promise.all([
        fetch(`${ENDPOINT_BASE}/summary`),
        fetch(`${ENDPOINT_BASE}/rules`),
        fetch(`${ENDPOINT_BASE}/items`),
      ]);
      if (!sumRes.ok || !rulesRes.ok || !itemsRes.ok) {
        throw new Error("Failed to load Donation & Inventory Rules telemetry.");
      }
      const sumData = await sumRes.json();
      const rulesData = await rulesRes.json();
      const itemsData = await itemsRes.json();
      setSummary(sumData);
      setRules(rulesData.rules ?? []);
      setItems(itemsData.items ?? []);
      if (!selectedItemId && itemsData.items?.length > 0) {
        setSelectedItemId(itemsData.items[0].item_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unknown error");
    } finally {
      setLoading(false);
    }
  }

  async function loadHistory(id: string) {
    try {
      const res = await fetch(`${ENDPOINT_BASE}/items/${id}/history`);
      if (!res.ok) return;
      const data = await res.json();
      setHistory(data.history ?? []);
    } catch {
      // ignore transient error
    }
  }

  useEffect(() => {
    void loadAll();
  }, []);

  useEffect(() => {
    if (selectedItemId) {
      void loadHistory(selectedItemId);
    }
  }, [selectedItemId]);

  async function handleCreateDonation(e: React.FormEvent) {
    e.preventDefault();
    if (!itemName.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`${ENDPOINT_BASE}/items`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          organization_id: "org-harborlight-main",
          source_system: "movingon",
          item_name: itemName.trim(),
          category,
          submitted_qty: Number(submittedQty),
          actor: "dashboard-operator",
          notes: "Submitted via Donation & Inventory Rules console",
        }),
      });
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        throw new Error(errBody.detail || "Failed to submit donation.");
      }
      const created = await res.json();
      setItemName("");
      setSubmittedQty(10);
      await loadAll();
      setSelectedItemId(created.item_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit donation.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="space-y-6 p-6 text-[#f7f5f2]">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#2e2925] pb-4">
        <div>
          <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wider text-[#b07d56]">
            <Package className="h-4 w-4" />
            <span>PR 1.16 · Harborlight Resource Engine</span>
          </div>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">
            Donation &amp; Inventory Rules
          </h1>
          <p className="mt-1 text-sm text-[#9c948b]">
            Only physically received and accepted quantities enter available inventory. Full item-level history is preserved across partial acceptance, rejection, damage, transfer, and distribution.
          </p>
        </div>
        <button
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-2 rounded-lg border border-[#2e2925] bg-[#1b1917] px-3 py-2 text-xs font-medium text-[#f7f5f2] hover:border-[#b07d56]"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-500/40 bg-red-950/30 px-4 py-3 text-sm text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <div className="rounded-xl border border-[#2e2925] bg-[#1b1917] p-4">
          <div className="text-xs text-[#9c948b]">Submitted vs Available</div>
          <div className="mt-1 text-2xl font-semibold">
            {summary?.total_submitted_qty ?? 0} <span className="text-sm text-[#9c948b]">→</span>{" "}
            <span className="text-emerald-400">{summary?.total_available_inventory_qty ?? 0}</span>
          </div>
          <div className="mt-1 text-[11px] text-[#9c948b]">Submitted is never accepted stock</div>
        </div>
        <div className="rounded-xl border border-[#2e2925] bg-[#1b1917] p-4">
          <div className="text-xs text-[#9c948b]">Physically Received &amp; Accepted</div>
          <div className="mt-1 text-2xl font-semibold">
            {summary?.total_received_qty ?? 0} / {summary?.total_accepted_qty ?? 0}
          </div>
          <div className="mt-1 text-[11px] text-[#9c948b]">Received / Accepted units</div>
        </div>
        <div className="rounded-xl border border-[#2e2925] bg-[#1b1917] p-4">
          <div className="text-xs text-[#9c948b]">Rejected / Damaged / Distributed</div>
          <div className="mt-1 text-2xl font-semibold">
            {summary?.total_rejected_qty ?? 0} / {summary?.total_damaged_qty ?? 0} / {summary?.total_distributed_qty ?? 0}
          </div>
          <div className="mt-1 text-[11px] text-[#9c948b]">Tracked in item-level ledger</div>
        </div>
        <div className="rounded-xl border border-[#2e2925] bg-[#1b1917] p-4">
          <div className="text-xs text-[#9c948b]">Rule Violations Blocked</div>
          <div className="mt-1 text-2xl font-semibold text-[#b07d56]">
            {summary?.violations_blocked ?? 0}
          </div>
          <div className="mt-1 text-[11px] text-[#9c948b]">{summary?.rules_count ?? 5} active blocking invariants</div>
        </div>
      </div>

      {/* Canonical Rules */}
      <div className="rounded-xl border border-[#2e2925] bg-[#1b1917] p-4">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold">
          <ShieldCheck className="h-4 w-4 text-[#b07d56]" />
          <span>Enforced Donation &amp; Inventory Invariants</span>
        </div>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {rules.map((r) => (
            <div key={r.rule_id} className="rounded-lg border border-[#2e2925] bg-[#11100f] p-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-semibold text-[#b07d56]">{r.rule_id}</span>
                <span className="inline-flex items-center gap-1 rounded bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-300">
                  <CheckCircle2 className="h-3 w-3" /> {r.enforcement}
                </span>
              </div>
              <div className="mt-1 text-xs font-medium text-[#f7f5f2]">{r.statement}</div>
              <div className="mt-1 font-mono text-[11px] text-[#9c948b]">{r.invariant}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Submit Donation Form */}
      <form
        onSubmit={(e) => void handleCreateDonation(e)}
        className="flex flex-wrap items-end gap-3 rounded-xl border border-[#2e2925] bg-[#1b1917] p-4"
      >
        <div className="min-w-[200px] flex-1">
          <label className="block text-xs text-[#9c948b]">New Donation Item</label>
          <input
            type="text"
            value={itemName}
            onChange={(e) => setItemName(e.target.value)}
            placeholder="e.g. Blankets (Wool)"
            className="mt-1 w-full rounded-lg border border-[#2e2925] bg-[#11100f] px-3 py-2 text-sm text-[#f7f5f2] focus:border-[#b07d56] focus:outline-none"
          />
        </div>
        <div className="w-36">
          <label className="block text-xs text-[#9c948b]">Category</label>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="mt-1 w-full rounded-lg border border-[#2e2925] bg-[#11100f] px-3 py-2 text-sm text-[#f7f5f2]"
          >
            <option value="clothing">clothing</option>
            <option value="food">food</option>
            <option value="furniture">furniture</option>
            <option value="hygiene">hygiene</option>
          </select>
        </div>
        <div className="w-32">
          <label className="block text-xs text-[#9c948b]">Submitted Qty</label>
          <input
            type="number"
            min={1}
            value={submittedQty}
            onChange={(e) => setSubmittedQty(Number(e.target.value))}
            className="mt-1 w-full rounded-lg border border-[#2e2925] bg-[#11100f] px-3 py-2 text-sm text-[#f7f5f2]"
          />
        </div>
        <button
          type="submit"
          disabled={submitting || !itemName.trim()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#b07d56] px-4 py-2 text-sm font-medium text-[#11100f] hover:bg-[#c4916a] disabled:opacity-50"
        >
          <Plus className="h-4 w-4" />
          Submit Donation (0 Stock)
        </button>
      </form>

      {/* Items Table + Immutable History Ledger */}
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="rounded-xl border border-[#2e2925] bg-[#1b1917] p-4 lg:col-span-2">
          <h2 className="mb-3 text-sm font-semibold">Tracked Donation Items</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-[#2e2925] text-[#9c948b]">
                  <th className="py-2 pr-3">Item</th>
                  <th className="py-2 pr-3">Stage</th>
                  <th className="py-2 pr-3 text-right">Sub</th>
                  <th className="py-2 pr-3 text-right">Col</th>
                  <th className="py-2 pr-3 text-right">Rec</th>
                  <th className="py-2 pr-3 text-right">Acc</th>
                  <th className="py-2 text-right">Avail</th>
                </tr>
              </thead>
              <tbody>
                {items.map((item) => {
                  const selected = item.item_id === selectedItemId;
                  return (
                    <tr
                      key={item.item_id}
                      onClick={() => setSelectedItemId(item.item_id)}
                      className={`cursor-pointer border-b border-[#2e2925]/60 transition ${
                        selected ? "bg-[#b07d56]/15" : "hover:bg-[#11100f]/60"
                      }`}
                    >
                      <td className="py-2.5 pr-3">
                        <div className="font-medium text-[#f7f5f2]">{item.item_name}</div>
                        <div className="font-mono text-[10px] text-[#9c948b]">
                          {item.item_id} · {item.source_system}
                        </div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <span className="rounded bg-[#11100f] px-2 py-0.5 font-mono text-[11px] text-[#b07d56]">
                          {item.stage}
                        </span>
                      </td>
                      <td className="py-2.5 pr-3 text-right font-mono">{item.submitted_qty}</td>
                      <td className="py-2.5 pr-3 text-right font-mono">{item.collected_qty}</td>
                      <td className="py-2.5 pr-3 text-right font-mono">{item.received_qty}</td>
                      <td className="py-2.5 pr-3 text-right font-mono">{item.accepted_qty}</td>
                      <td className="py-2.5 text-right font-mono font-semibold text-emerald-400">
                        {item.available_inventory_qty}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>

        <div className="rounded-xl border border-[#2e2925] bg-[#1b1917] p-4">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold">
            <History className="h-4 w-4 text-[#b07d56]" />
            <span>Item-Level History Ledger</span>
          </div>
          {history.length === 0 ? (
            <div className="text-xs text-[#9c948b]">Select an item to inspect its immutable history.</div>
          ) : (
            <div className="space-y-2.5">
              {history.map((ev) => (
                <div key={ev.event_id} className="rounded-lg border border-[#2e2925] bg-[#11100f] p-2.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-semibold text-[#b07d56]">{ev.event_type}</span>
                    <span className="font-mono text-[10px] text-[#9c948b]">{ev.rule_checked}</span>
                  </div>
                  <div className="mt-1 text-[#f7f5f2]">{ev.notes}</div>
                  <div className="mt-1 flex items-center justify-between font-mono text-[10px] text-[#9c948b]">
                    <span>qty: {ev.quantity} · avail: {ev.available_inventory_after}</span>
                    <span>{ev.actor}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
