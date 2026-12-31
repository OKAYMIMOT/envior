import { useState } from "react";
import { FolderPlus, GitBranch, Play, Sparkles, ThumbsDown, ThumbsUp } from "lucide-react";
import { API_BASE, createProject, getApiToken, type Project } from "../api/client";

const LOCAL_BRIDGE = "http://127.0.0.1:8787";

interface LocalEditRun {
  run_id: string;
  repo_slug: string;
  branch: string;
  prompt: string;
  think_notes: string;
  changed_files: string[];
  git_diff: string;
  tests_passed: boolean;
  test_output: string;
  status: string;
}

export function ProjectStudioView({
  projects,
  onCreated,
  onOpenPreview,
}: {
  projects: Project[];
  onCreated: () => void | Promise<void>;
  onOpenPreview: (slug: string) => void;
}) {
  // New Project Wizard (Harborlight-grade scaffold)
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [prompt, setPrompt] = useState("");
  const [creating, setCreating] = useState(false);
  const [wizardMsg, setWizardMsg] = useState("");
  const [createdSlug, setCreatedSlug] = useState<string | null>(null);

  // Prompt-to-Edit Studio
  const [editRepo, setEditRepo] = useState(projects[0]?.slug || "envior");
  const [editPrompt, setEditPrompt] = useState("");
  const [editing, setEditing] = useState(false);
  const [editRun, setEditRun] = useState<LocalEditRun | null>(null);
  const [editMsg, setEditMsg] = useState("");

  function bridgeHeaders(): Record<string, string> {
    const token = getApiToken();
    const h: Record<string, string> = { "Content-Type": "application/json" };
    if (token) h["Authorization"] = `Bearer ${token}`;
    return h;
  }

  async function handleCreateFullProject(ev: React.FormEvent) {
    ev.preventDefault();
    const cleanName = name.trim();
    const cleanSlug = (slug.trim() || cleanName.toLowerCase().replace(/[^a-z0-9]+/g, "-")).replace(/^-|-$/g, "");
    const cleanPrompt = prompt.trim() || `Build ${cleanName} with Harborlight-grade reliability, SQLite persistence, and full tests.`;
    if (!cleanName || !cleanSlug) return;
    setCreating(true);
    setWizardMsg("Creating ENVIOR project record and scaffolding Harborlight-grade workspace...");
    setCreatedSlug(null);
    try {
      await createProject({
        name: cleanName,
        slug: cleanSlug,
        owner_team: "core",
        description: cleanPrompt,
      });

      // Scaffold on control plane (so Product Viewer renders it immediately!)
      await fetch(`${API_BASE}/api/v1/inbox/scaffold-workspace`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slug: cleanSlug, name: cleanName, prompt: cleanPrompt }),
      });

      // Also scaffold local git repo via Local AI Bridge if online
      let localNote = "";
      try {
        const bRes = await fetch(`${LOCAL_BRIDGE}/projects/scaffold`, {
          method: "POST",
          headers: bridgeHeaders(),
          body: JSON.stringify({ slug: cleanSlug, name: cleanName, prompt: cleanPrompt, init_git: true }),
        });
        if (bRes.ok) {
          const bd = await bRes.json();
          localNote = bd.tests_passed ? " + Local Git repo & pytest PASSED!" : " + Local Git repo created.";
        }
      } catch {
        // Local bridge optional
      }

      setCreatedSlug(cleanSlug);
      setWizardMsg(`Project '${cleanName}' created & scaffolded with FastAPI + SQLite + UI + DESIGN.md + tests${localNote}`);
      setName("");
      setSlug("");
      setPrompt("");
      await onCreated();
    } catch (err) {
      setWizardMsg(err instanceof Error ? `Creation failed: ${err.message}` : "Creation failed.");
    } finally {
      setCreating(false);
    }
  }

  async function handlePromptEdit(ev: React.FormEvent) {
    ev.preventDefault();
    if (!editPrompt.trim()) return;
    setEditing(true);
    setEditRun(null);
    setEditMsg(`Running $0 Local AI (qwen3:8b + qwen2.5-coder:14b) on '${editRepo}'...`);
    try {
      const res = await fetch(`${LOCAL_BRIDGE}/ai/think-and-edit`, {
        method: "POST",
        headers: bridgeHeaders(),
        body: JSON.stringify({
          repo_slug: editRepo,
          prompt: editPrompt.trim(),
          auto_push: false,
          use_ollama: true,
        }),
      });
      if (!res.ok) {
        const txt = await res.text();
        setEditMsg(`Bridge returned ${res.status}: ${txt}`);
        return;
      }
      const data = (await res.json()) as LocalEditRun & { error?: string; action_type?: string };
      setEditRun(data);
      if (data.status === "failed_no_edits") {
        setEditMsg(data.error || "Local AI did not produce valid edits. Check Ollama / prompt specificity.");
      } else if (data.action_type === "github_harvest") {
        setEditPrompt("");
        setEditMsg(data.think_notes || "Harvested GitHub features.");
      } else {
        setEditPrompt("");
        setEditMsg(
          data.tests_passed
            ? `Ready on branch ${data.branch} — Tests PASSED. Approve & Push or Reject & Revert below.`
            : `Edited on branch ${data.branch} — inspect test output or Reject & Revert.`
        );
      }
    } catch {
      setEditMsg(
        "Local AI Bridge (127.0.0.1:8787) is offline. Run `python scripts/envior_local_bridge.py` locally to enable $0 Ollama live code editing."
      );
    } finally {
      setEditing(false);
    }
  }

  async function decideEdit(decision: "approve" | "reject") {
    if (!editRun) return;
    setEditing(true);
    try {
      const endpoint = decision === "approve" ? "/git/approve-push" : "/git/reject-revert";
      const res = await fetch(`${LOCAL_BRIDGE}${endpoint}`, {
        method: "POST",
        headers: bridgeHeaders(),
        body: JSON.stringify({ run_id: editRun.run_id, push_remote: decision === "approve" }),
      });
      const data = await res.json();
      setEditRun((prev) => (prev ? { ...prev, status: data.status || decision } : null));
      setEditMsg(
        decision === "approve"
          ? `Merged commit ${data.commit_sha ?? ""}${data.pushed ? " and pushed to origin!" : " locally."}`
          : `Rejected and deleted branch ${editRun.branch}.`
      );
    } finally {
      setEditing(false);
    }
  }

  return (
    <div className="grid-2" style={{ gap: 16 }}>
      {/* Harborlight-Grade New Project Wizard */}
      <div className="card" style={{ padding: 18 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
          <FolderPlus size={17} color="var(--emerald)" />
          <h3 style={{ margin: 0, fontSize: 16 }}>New Project Wizard (Harborlight-Grade Scaffold)</h3>
        </div>
        <p style={{ margin: "0 0 12px", fontSize: 12.5, color: "var(--text-secondary)" }}>
          Creates a full runnable project (FastAPI + SQLite + dark UI + <code>DESIGN.md</code> + passing <code>pytest</code> suite) immediately live in <strong>Product Viewer</strong>.
        </p>
        <form onSubmit={(e) => void handleCreateFullProject(e)} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ display: "flex", gap: 8 }}>
            <input
              className="input"
              style={{ flex: 1 }}
              placeholder="Project Name (e.g. Client Ops Portal)"
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                if (!slug) {
                  setSlug(e.target.value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""));
                }
              }}
              required
            />
            <input
              className="input"
              style={{ width: 170 }}
              placeholder="slug"
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
              required
            />
          </div>
          <textarea
            className="input"
            rows={3}
            placeholder="Describe what this app should do..."
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            required
          />
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <button type="submit" className="btn btn-primary" disabled={creating}>
              <Play size={14} /> {creating ? "Scaffolding..." : "Create & Scaffold App"}
            </button>
            {createdSlug && (
              <button
                type="button"
                className="btn"
                onClick={() => onOpenPreview(createdSlug)}
              >
                Open Live Preview →
              </button>
            )}
          </div>
        </form>
        {wizardMsg && <div style={{ marginTop: 10, fontSize: 12.5, color: "var(--emerald)", fontWeight: 600 }}>{wizardMsg}</div>}
      </div>

      {/* Prompt-to-Edit Studio ($0 Local AI) */}
      <div className="card" style={{ padding: 18 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
          <Sparkles size={17} color="var(--accent)" />
          <h3 style={{ margin: 0, fontSize: 16 }}>Prompt-to-Edit Studio ($0 Local AI)</h3>
        </div>
        <p style={{ margin: "0 0 12px", fontSize: 12.5, color: "var(--text-secondary)" }}>
          Prompt any of your projects to plan, edit real code on a Git branch, run tests, and <strong>Approve &amp; Push</strong> or <strong>Reject &amp; Revert</strong>.
        </p>
        <form onSubmit={(e) => void handlePromptEdit(e)} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <select className="select" value={editRepo} onChange={(e) => setEditRepo(e.target.value)}>
            {Array.from(new Set(["envior", "harborlight", "filmbrain", "movingon", ...projects.map((p) => p.slug)])).map(
              (r) => (
                <option key={r} value={r}>
                  Project: {r}
                </option>
              )
            )}
          </select>
          <textarea
            className="input"
            rows={3}
            placeholder="e.g. Add a CSV export endpoint to inventory and a matching pytest test..."
            value={editPrompt}
            onChange={(e) => setEditPrompt(e.target.value)}
            required
          />
          <button type="submit" className="btn btn-primary" disabled={editing}>
            <Sparkles size={14} /> {editing ? "Thinking & Editing..." : "Think, Edit & Test ($0 Local AI)"}
          </button>
        </form>
        {editMsg && <div style={{ marginTop: 10, fontSize: 12.5, color: "var(--accent)", fontWeight: 600 }}>{editMsg}</div>}

        {editRun && (
          <div style={{ marginTop: 12, padding: 12, borderRadius: 8, border: "1px solid var(--border)" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap", marginBottom: 8 }}>
              <span style={{ fontSize: 12.5, display: "inline-flex", alignItems: "center", gap: 6 }}>
                <GitBranch size={13} /> <code>{editRun.branch}</code> ({editRun.status})
              </span>
              {editRun.status === "awaiting_decision" && (
                <div style={{ display: "flex", gap: 6 }}>
                  <button type="button" className="btn btn-primary btn-sm" disabled={editing || !editRun.tests_passed} onClick={() => void decideEdit("approve")}>
                    <ThumbsUp size={12} /> Approve &amp; Push
                  </button>
                  <button type="button" className="btn btn-sm" disabled={editing} onClick={() => void decideEdit("reject")} style={{ color: "#f87171" }}>
                    <ThumbsDown size={12} /> Reject
                  </button>
                </div>
              )}
            </div>
            <pre style={{ margin: 0, padding: 8, borderRadius: 6, background: "#0d1117", color: "#93c5fd", fontSize: 11.5, maxHeight: 160, overflow: "auto", whiteSpace: "pre-wrap" }}>
              {editRun.git_diff}
            </pre>
          </div>
        )}
      </div>
    </div>
  );
}
