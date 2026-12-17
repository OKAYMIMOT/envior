"""HTML UI view for PR QA-39 — Production Deployment Infrastructure."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.deployment_models import EnvironmentTier
from app.deployment_service import get_deployment_service

deployment_ui_router = APIRouter(tags=["deployment-ui"])


@deployment_ui_router.get("/ui/deployment", response_class=HTMLResponse)
def deployment_dashboard() -> HTMLResponse:
    service = get_deployment_service()
    envs = service.list_environments()
    preflight = service.run_preflight(EnvironmentTier.PRODUCTION)
    releases = service.list_releases()[:10]
    secrets = service.list_secrets()

    env_cards = "".join(
        f"""
        <div class="card">
          <h3>{env.environment.value.upper()}</h3>
          <p><strong>Active Version:</strong> {env.active_version}</p>
          <p><strong>URL:</strong> {env.base_url}</p>
          <p><strong>Replicas:</strong> {env.replicas} | <strong>TLS:</strong> {"Enabled" if env.tls_enabled else "Disabled"}</p>
          <p><strong>KMS Provider:</strong> {env.kms_provider}</p>
          <p><strong>Mode:</strong> {"Maintenance" if env.maintenance_mode else "Serving"}</p>
        </div>
        """
        for env in envs
    )

    check_rows = "".join(
        f"""
        <tr>
          <td>{c.name}</td>
          <td><span class="badge {'ok' if c.passed else 'fail'}">{'PASS' if c.passed else 'FAIL'}</span></td>
          <td>{c.detail}</td>
        </tr>
        """
        for c in preflight.checks
    )

    release_rows = "".join(
        f"""
        <tr>
          <td>{r.release_id}</td>
          <td>{r.environment.value}</td>
          <td>{r.version}</td>
          <td>{r.status.value}</td>
          <td>{r.deployed_by}</td>
          <td>{r.notes}</td>
        </tr>
        """
        for r in releases
    )

    secret_rows = "".join(
        f"""
        <tr>
          <td>{s.key_name}</td>
          <td>{s.provider}</td>
          <td>{s.rotation_days}d</td>
          <td><span class="badge {'ok' if s.is_configured else 'fail'}">{'Configured' if s.is_configured else 'Missing'}</span></td>
        </tr>
        """
        for s in secrets
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Harborlight — Production Deployment Infrastructure</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; background: #f8f7f4; color: #1f2933; }}
    header {{ background: #1e3a5f; color: #ffffff; padding: 1.25rem 2rem; }}
    main {{ max-width: 1100px; margin: 1.5rem auto; padding: 0 1.5rem 2rem; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }}
    .card {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 10px; padding: 1rem 1.25rem; box-shadow: 0 1px 2px rgba(0,0,0,0.04); }}
    table {{ width: 100%; border-collapse: collapse; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden; margin-bottom: 1.5rem; }}
    th, td {{ text-align: left; padding: 0.65rem 0.9rem; border-bottom: 1px solid #edf2f7; font-size: 0.92rem; }}
    th {{ background: #f1f5f9; font-weight: 600; }}
    .badge {{ display: inline-block; padding: 0.15rem 0.55rem; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }}
    .badge.ok {{ background: #dcfce7; color: #166534; }}
    .badge.fail {{ background: #fee2e2; color: #991b1b; }}
  </style>
</head>
<body>
  <header>
    <h1>Harborlight — Production Deployment Infrastructure</h1>
    <p>Big Bear Food Bank | Release Management, KMS Secrets Metadata &amp; Pre-flight Readiness</p>
  </header>
  <main>
    <h2>Environments</h2>
    <div class="grid">{env_cards}</div>

    <h2>Production Pre-flight Readiness: <span class="badge {'ok' if preflight.ready else 'fail'}">{'READY' if preflight.ready else 'NOT READY'}</span></h2>
    <table>
      <thead><tr><th>Check</th><th>Status</th><th>Detail</th></tr></thead>
      <tbody>{check_rows}</tbody>
    </table>

    <h2>Recent Releases</h2>
    <table>
      <thead><tr><th>ID</th><th>Env</th><th>Version</th><th>Status</th><th>Deployed By</th><th>Notes</th></tr></thead>
      <tbody>{release_rows}</tbody>
    </table>

    <h2>Secrets &amp; KMS Metadata</h2>
    <table>
      <thead><tr><th>Key Name</th><th>Provider</th><th>Rotation Policy</th><th>Status</th></tr></thead>
      <tbody>{secret_rows}</tbody>
    </table>
  </main>
</body>
</html>"""
    return HTMLResponse(content=html)
