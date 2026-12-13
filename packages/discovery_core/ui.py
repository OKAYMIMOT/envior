"""Main interactive web UI for the ENVIOR Discovery Core service."""

from __future__ import annotations

from packages.discovery_core.config import DiscoveryCoreSettings


def render_discovery_core_ui(cfg: DiscoveryCoreSettings) -> str:
    """Render the main Discovery Core Workbench HTML interface."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ENVIOR Discovery Core — Research Workbench</title>
  <style>
    :root {{
      --bg: #0b0d12;
      --surface: #131722;
      --surface-2: #1a2030;
      --border: #273046;
      --text: #eef2ff;
      --muted: #94a3b8;
      --accent: #f59e0b;
      --accent-soft: rgba(245, 158, 11, 0.14);
      --green: #22c55e;
      --red: #ef4444;
      --blue: #38bdf8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 16px 24px;
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      flex-wrap: wrap;
      gap: 12px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 12px;
    }}
    .logo {{
      width: 36px;
      height: 36px;
      border-radius: 10px;
      background: linear-gradient(135deg, #f59e0b, #ea580c);
      display: grid;
      place-items: center;
      font-weight: 800;
      color: #0b0d12;
      font-size: 16px;
    }}
    .brand h1 {{
      margin: 0;
      font-size: 18px;
      letter-spacing: -0.01em;
    }}
    .brand p {{
      margin: 0;
      font-size: 12px;
      color: var(--muted);
    }}
    .header-actions {{
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
    }}
    .pill {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
      background: var(--surface-2);
      border: 1px solid var(--border);
    }}
    .dot {{
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--green);
    }}
    .btn {{
      padding: 7px 12px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }}
    .btn:hover {{ border-color: var(--accent); }}
    .btn-primary {{
      background: var(--accent);
      color: #0b0d12;
      border-color: var(--accent);
    }}
    main {{
      max-width: 1240px;
      margin: 0 auto;
      padding: 20px 24px 40px;
      display: flex;
      flex-direction: column;
      gap: 20px;
    }}
    .grid-4 {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 14px;
    }}
    .card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }}
    .metric-label {{
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
    }}
    .metric-value {{
      font-size: 24px;
      font-weight: 700;
      margin-top: 4px;
    }}
    .metric-sub {{
      font-size: 12px;
      color: var(--muted);
      margin-top: 2px;
    }}
    .tabs {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      border-bottom: 1px solid var(--border);
      padding-bottom: 12px;
    }}
    .tab {{
      padding: 7px 14px;
      border-radius: 8px;
      border: 1px solid transparent;
      background: transparent;
      color: var(--muted);
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }}
    .tab.active {{
      background: var(--accent-soft);
      color: var(--accent);
      border-color: rgba(245, 158, 11, 0.35);
    }}
    .two-col {{
      display: grid;
      grid-template-columns: 1fr 1.2fr;
      gap: 16px;
    }}
    @media (max-width: 860px) {{
      .two-col {{ grid-template-columns: 1fr; }}
    }}
    .section-title {{
      margin: 0 0 10px 0;
      font-size: 14px;
      font-weight: 700;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .cap-list {{
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .cap-item {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 10px 12px;
      border-radius: 8px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      cursor: pointer;
      transition: border-color 0.15s;
    }}
    .cap-item:hover {{ border-color: var(--accent); }}
    .cap-name {{ font-size: 13px; font-weight: 600; }}
    .cap-path {{ font-size: 11px; color: var(--blue); font-family: ui-monospace, SFMono-Regular, monospace; }}
    pre {{
      margin: 0;
      padding: 14px;
      border-radius: 10px;
      background: #080a0f;
      border: 1px solid var(--border);
      color: #e2e8f0;
      font-size: 12px;
      overflow: auto;
      max-height: 440px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .factory-row {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      align-items: center;
      margin-bottom: 12px;
    }}
    .text-input {{
      flex: 1;
      min-width: 240px;
      padding: 9px 12px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: #080a0f;
      color: var(--text);
      font-size: 13px;
    }}
    .editor-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
      margin-top: 12px;
    }}
    @media (max-width: 860px) {{
      .editor-grid {{ grid-template-columns: 1fr; }}
    }}
    textarea.code-box {{
      width: 100%;
      min-height: 150px;
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: #080a0f;
      color: #e2e8f0;
      font-size: 12px;
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      resize: vertical;
    }}
    .finding-pill {{
      display: inline-block;
      padding: 4px 8px;
      border-radius: 6px;
      font-size: 11px;
      font-weight: 600;
      background: var(--accent-soft);
      color: var(--accent);
      margin-right: 6px;
    }}
    .status-banner {{
      margin-top: 10px;
      padding: 10px 12px;
      border-radius: 8px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      font-size: 12.5px;
      color: var(--blue);
      display: none;
    }}
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <div class="logo">DC</div>
      <div>
        <h1>ENVIOR Discovery Core</h1>
        <p>Research Workbench &amp; Knowledge Discovery Platform &middot; v{cfg.service_version} ({cfg.environment})</p>
      </div>
    </div>
    <div class="header-actions">
      <span class="pill" id="status-pill"><span class="dot" id="status-dot"></span><span id="status-text">Checking...</span></span>
      <button class="btn" onclick="refreshAll()">Refresh Live Data</button>
      <a class="btn btn-primary" href="/docs" target="_blank" rel="noreferrer">OpenAPI Docs</a>
    </div>
  </header>

  <main>
    <section class="card">
      <h2 class="section-title">
        <span>1. Start Discovery &rarr; 2. Brainstorm in ChatGPT &rarr; 3. Build &amp; Test in ENVIOR</span>
        <span class="cap-path">Full Discovery Core Ecosystem</span>
      </h2>
      <p style="margin: 0 0 12px 0; font-size: 12.5px; color: var(--muted);">
        Type any simple prompt, industry, or sub-industry. Discovery Core will surface unsolved questions, discrepancies, and a system that needs help, then prepare a brainstorm prompt for ChatGPT to create your <code>roadmap.md</code> and <code>prs.md</code> for ENVIOR.
      </p>

      <div class="factory-row">
        <input
          id="research-focus"
          class="text-input"
          placeholder="Type a simple prompt, industry, or sub-industry (e.g., healthcare billing, cold-chain logistics, urban food recovery)..."
        />
        <button class="btn" onclick="runFullyAutonomous()">Run Fully Autonomous</button>
        <button class="btn" onclick="beginEcosystemResearch()">Preview Research</button>
        <button class="btn" onclick="copyChatGptPrompt()">Copy ChatGPT Prompt</button>
        <button class="btn" onclick="openChatGptWithPrompt()">Open ChatGPT</button>
      </div>

      <div id="research-findings" style="display:none; margin-bottom: 12px;"></div>

      <div style="margin-bottom: 10px;">
        <div class="metric-label" style="margin-bottom: 4px;">Step 2: ChatGPT Brainstorm &rarr; Roadmap + PR Prompt</div>
        <textarea id="chatgpt-prompt-box" class="code-box" style="min-height: 92px;" placeholder="Type an industry or prompt above and click 'Start Discovery'..."></textarea>
      </div>

      <div class="editor-grid">
        <div>
          <div class="metric-label" style="margin-bottom: 4px;">Step 3a: roadmap.md (Paste from ChatGPT or Edit Auto-Draft)</div>
          <textarea id="roadmap-md-box" class="code-box" placeholder="# Project Roadmap..."></textarea>
        </div>
        <div>
          <div class="metric-label" style="margin-bottom: 4px;">Step 3b: prs.md (Paste from ChatGPT or Edit Auto-Draft)</div>
          <textarea id="prs-md-box" class="code-box" placeholder="### PR 1.1 — ..."></textarea>
        </div>
      </div>

      <div class="factory-row" style="margin-top: 12px; margin-bottom: 0;">
        <input id="project-slug-input" class="text-input" style="max-width: 260px;" value="discovered-solution" placeholder="project-slug" />
        <button class="btn btn-primary" onclick="launchEnviorFactory(true)">Send to ENVIOR &amp; Start Building + Testing</button>
        <button class="btn" onclick="launchEnviorFactory(false)">Save to ENVIOR Inbox Only</button>
      </div>
      <div id="factory-status" class="status-banner"></div>
    </section>

    <section class="grid-4">
      <div class="card">
        <div class="metric-label">Service Status</div>
        <div class="metric-value" id="m-status">--</div>
        <div class="metric-sub" id="m-uptime">Uptime: --</div>
      </div>
      <div class="card">
        <div class="metric-label">Wired Capabilities</div>
        <div class="metric-value" id="m-caps">--</div>
        <div class="metric-sub">Active Discovery Core modules</div>
      </div>
      <div class="card">
        <div class="metric-label">Investigations</div>
        <div class="metric-value" id="m-investigations">--</div>
        <div class="metric-sub">Workspace investigation items</div>
      </div>
      <div class="card">
        <div class="metric-label">Security Posture</div>
        <div class="metric-value" id="m-security">--</div>
        <div class="metric-sub" id="m-schema">Schema v{cfg.schema_version}</div>
      </div>
    </section>

    <section class="card">
      <div class="tabs">
        <button class="tab active" onclick="selectEndpoint('/api/v1/workspace/investigations', this)">Investigations Workspace</button>
        <button class="tab" onclick="selectEndpoint('/api/v1/workspace/review', this)">Review Queue</button>
        <button class="tab" onclick="selectEndpoint('/api/v1/capabilities/wired', this)">Wired Capabilities</button>
        <button class="tab" onclick="selectEndpoint('/api/v1/ops/telemetry', this)">Ops Telemetry</button>
        <button class="tab" onclick="selectEndpoint('/api/v1/ops/security-report', this)">Security Report</button>
        <button class="tab" onclick="selectEndpoint('/ready', this)">Readiness</button>
      </div>

      <div class="two-col" style="margin-top: 16px;">
        <div>
          <h2 class="section-title">Discovery Core Modules</h2>
          <div class="cap-list" id="cap-list"></div>
        </div>
        <div>
          <h2 class="section-title">
            <span id="inspector-title">Live Response: /api/v1/workspace/investigations</span>
            <span class="cap-path" id="inspector-status"></span>
          </h2>
          <pre id="inspector-output">Loading...</pre>
        </div>
      </div>
    </section>
  </main>

  <script>
    const MODULES = [
      {{ name: "Workspace Investigations", path: "/api/v1/workspace/investigations" }},
      {{ name: "Workspace Review", path: "/api/v1/workspace/review" }},
      {{ name: "Wired Capabilities", path: "/api/v1/capabilities/wired" }},
      {{ name: "Ops Telemetry", path: "/api/v1/ops/telemetry" }},
      {{ name: "Security Report", path: "/api/v1/ops/security-report" }},
      {{ name: "Service Health", path: "/health" }},
      {{ name: "Service Version", path: "/version" }},
      {{ name: "Service Readiness", path: "/ready" }}
    ];

    function renderModules() {{
      const el = document.getElementById("cap-list");
      el.innerHTML = MODULES.map(m => `
        <div class="cap-item" onclick="loadEndpoint('${{m.path}}')">
          <span class="cap-name">${{m.name}}</span>
          <span class="cap-path">${{m.path}}</span>
        </div>
      `).join("");
    }}

    async function loadEndpoint(path) {{
      const title = document.getElementById("inspector-title");
      const statusEl = document.getElementById("inspector-status");
      const out = document.getElementById("inspector-output");
      title.textContent = "Live Response: " + path;
      statusEl.textContent = "Fetching...";
      try {{
        const res = await fetch(path);
        const text = await res.text();
        statusEl.textContent = "HTTP " + res.status;
        try {{
          out.textContent = JSON.stringify(JSON.parse(text), null, 2);
        }} catch {{
          out.textContent = text;
        }}
      }} catch (err) {{
        statusEl.textContent = "Error";
        out.textContent = String(err);
      }}
    }}

    function selectEndpoint(path, btn) {{
      document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
      if (btn) btn.classList.add("active");
      loadEndpoint(path);
    }}

    async function refreshAll() {{
      try {{
        const [healthRes, capsRes, invRes, secRes] = await Promise.all([
          fetch("/health"),
          fetch("/api/v1/capabilities/wired"),
          fetch("/api/v1/workspace/investigations"),
          fetch("/api/v1/ops/security-report")
        ]);
        const health = await healthRes.json();
        const caps = await capsRes.json();
        const inv = await invRes.json();
        const sec = await secRes.json();

        document.getElementById("status-text").textContent = health.status === "ok" ? "Online" : health.status;
        document.getElementById("m-status").textContent = (health.status || "ok").toUpperCase();
        document.getElementById("m-uptime").textContent = "Uptime: " + (health.uptime_seconds ?? 0) + "s";
        document.getElementById("m-caps").textContent = Array.isArray(caps.capabilities) ? caps.capabilities.length : "--";

        const invCount = Array.isArray(inv.problems)
          ? inv.problems.length + (inv.questions?.length || 0) + (inv.hypotheses?.length || 0)
          : (typeof inv.total === "number" ? inv.total : 0);
        document.getElementById("m-investigations").textContent = invCount;
        document.getElementById("m-security").textContent = (sec.status || "pass").toUpperCase();
      }} catch (err) {{
        document.getElementById("status-text").textContent = "Offline";
        document.getElementById("status-dot").style.background = "var(--red)";
      }}
      loadEndpoint("/api/v1/workspace/investigations");
    }}

    async function runFullyAutonomous() {{
      const focus = document.getElementById("research-focus").value.trim();
      const statusEl = document.getElementById("factory-status");
      statusEl.style.display = "block";
      statusEl.textContent = "Running full autonomous factory: Discovering problems & discrepancies -> Brainstorming iterations -> Generating roadmap.md & prs.md -> Launching ENVIOR...";
      try {{
        const res = await fetch("/api/v1/factory/autonomous", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ focus_area: focus }})
        }});
        const data = await res.json();
        document.getElementById("chatgpt-prompt-box").value = data.chatgpt_prompt || "";
        document.getElementById("roadmap-md-box").value = data.draft_roadmap_md || "";
        document.getElementById("prs-md-box").value = data.draft_prs_md || "";
        document.getElementById("project-slug-input").value = data.suggested_slug || "discovered-solution";

        const findingsEl = document.getElementById("research-findings");
        findingsEl.style.display = "block";
        const oppHtml = data.target_opportunity
          ? `<div style="margin-bottom:8px;padding:10px 12px;border-radius:8px;background:var(--surface-2);border:1px solid var(--accent);font-size:12.5px;"><strong>Target Opportunity:</strong> ${{data.target_opportunity}}</div>`
          : "";
        const dHtml = (data.discovered_problems || []).map(p =>
          `<div style="margin-bottom:6px;font-size:12.5px;"><span class="finding-pill">${{p.id}} &middot; ${{p.system || p.category}}</span>${{p.title}}</div>`
        ).join("");
        const qHtml = (data.unsolved_questions || []).map(q =>
          `<div style="margin-bottom:4px;font-size:12px;color:var(--muted);">&bull; <em>Unsolved Question:</em> ${{q}}</div>`
        ).join("");
        findingsEl.innerHTML = oppHtml + dHtml + qHtml;

        const triggered = data.launch && data.launch.runner && data.launch.runner.triggered;
        statusEl.textContent = triggered
          ? `AUTONOMOUS FACTORY LAUNCHED (${{data.brainstorm_source}})! Saved roadmap.md + prs.md into ENVIOR & started qwen2.5-coder:7b multi-subagent build + POC Lab.`
          : `Autonomous plan generated (${{data.brainstorm_source}}) & saved to ENVIOR inbox (${{data.launch?.roadmap_file}}).`;
      }} catch (err) {{
        statusEl.textContent = "Autonomous launch failed: " + String(err);
      }}
    }}

    async function beginEcosystemResearch() {{
      const focus = document.getElementById("research-focus").value.trim();
      const statusEl = document.getElementById("factory-status");
      statusEl.style.display = "block";
      statusEl.textContent = "Scanning Discovery Core ecosystem for problems, errors, and workflow obstructions...";
      try {{
        const res = await fetch("/api/v1/factory/research", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ focus_area: focus }})
        }});
        const data = await res.json();
        document.getElementById("chatgpt-prompt-box").value = data.chatgpt_prompt || "";
        document.getElementById("roadmap-md-box").value = data.draft_roadmap_md || "";
        document.getElementById("prs-md-box").value = data.draft_prs_md || "";
        document.getElementById("project-slug-input").value = data.suggested_slug || "discovered-solution";

        const findingsEl = document.getElementById("research-findings");
        findingsEl.style.display = "block";
        const oppHtml = data.target_opportunity
          ? `<div style="margin-bottom:8px;padding:10px 12px;border-radius:8px;background:var(--surface-2);border:1px solid var(--accent);font-size:12.5px;"><strong>Target Opportunity:</strong> ${{data.target_opportunity}}</div>`
          : "";
        const qHtml = (data.unsolved_questions || []).map(q =>
          `<div style="margin-bottom:4px;font-size:12px;color:var(--muted);">&bull; <em>Unsolved Question:</em> ${{q}}</div>`
        ).join("");
        const dHtml = (data.discovered_problems || []).map(p =>
          `<div style="margin-bottom:6px;font-size:12.5px;"><span class="finding-pill">${{p.id}} &middot; ${{p.system || p.category}}</span>${{p.title}}</div>`
        ).join("");
        findingsEl.innerHTML = oppHtml + dHtml + qHtml;
        statusEl.textContent = `Discovery complete: surfaced ${{(data.unsolved_questions || []).length}} unsolved questions & ${{(data.discovered_problems || []).length}} discrepancies. Copy the Brainstorm Prompt to ChatGPT, then paste roadmap.md & prs.md below.`;
      }} catch (err) {{
        statusEl.textContent = "Research failed: " + String(err);
      }}
    }}

    function openChatGptWithPrompt() {{
      const text = document.getElementById("chatgpt-prompt-box").value.trim();
      const url = text
        ? "https://chatgpt.com/?q=" + encodeURIComponent(text)
        : "https://chatgpt.com";
      window.open(url, "_blank", "noopener,noreferrer");
    }}

    async function copyChatGptPrompt() {{
      const text = document.getElementById("chatgpt-prompt-box").value;
      const statusEl = document.getElementById("factory-status");
      statusEl.style.display = "block";
      if (!text) {{
        statusEl.textContent = "Click 'Begin Ecosystem Research' first to generate the ChatGPT prompt.";
        return;
      }}
      try {{
        await navigator.clipboard.writeText(text);
        statusEl.textContent = "Copied prompt to clipboard! Paste into free-tier ChatGPT, then paste roadmap.md and prs.md below.";
      }} catch {{
        statusEl.textContent = "Prompt ready in box above — select and copy (Ctrl+C).";
      }}
    }}

    async function launchEnviorFactory(autoStart) {{
      const slug = document.getElementById("project-slug-input").value.trim() || "discovered-solution";
      const roadmapMd = document.getElementById("roadmap-md-box").value.trim();
      const prsMd = document.getElementById("prs-md-box").value.trim();
      const statusEl = document.getElementById("factory-status");
      statusEl.style.display = "block";
      if (!roadmapMd || !prsMd) {{
        statusEl.textContent = "Both roadmap.md and prs.md are required. Run 'Begin Ecosystem Research' or paste them from ChatGPT.";
        return;
      }}
      statusEl.textContent = autoStart
        ? "Inserting roadmap.md & prs.md into ENVIOR project-inbox and launching autonomous build..."
        : "Saving roadmap.md & prs.md into ENVIOR project-inbox...";
      try {{
        const res = await fetch("/api/v1/factory/launch-envior", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify({{ project_slug: slug, roadmap_md: roadmapMd, prs_md: prsMd, auto_start: autoStart }})
        }});
        const data = await res.json();
        const triggered = data.runner && data.runner.triggered;
        statusEl.textContent = triggered
          ? `Saved to ENVIOR inbox & LAUNCHED autonomous build! (${{data.roadmap_file}} + ${{data.prs_file}})`
          : `Saved to ENVIOR inbox (${{data.roadmap_file}} + ${{data.prs_file}}).` + (data.runner && data.runner.error ? ` Bridge note: ${{data.runner.error}}` : "");
      }} catch (err) {{
        statusEl.textContent = "Launch failed: " + String(err);
      }}
    }}

    renderModules();
    refreshAll();
  </script>
</body>
</html>
"""
