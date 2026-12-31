"""FDE Security Lab API routes: SecurityGate, Evidence Bundles, Shadow Twin, Purple-Team Replay."""

from __future__ import annotations

import hashlib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.auth import require_permission
from packages.common_models.rbac import Permission, Role
from workers.provisioning.shadow_twin import import_compose_to_manifest
from workers.reporting.bundle import create_evidence_bundle
from workers.simulation.purple_team import run_purple_team_replay
from workers.testing.security_gate import SecurityGate

router = APIRouter(prefix="/api/v1", tags=["fde-security-lab"])
CreateRole = Annotated[Role, Depends(require_permission(Permission.PROJECT_CREATE))]


class SecurityGateRequest(BaseModel):
    repo_path: str
    target_url: str | None = None


class BundleRequest(BaseModel):
    project_slug: str
    sarif: dict[str, Any] = Field(default_factory=lambda: {"version": "2.1.0", "runs": []})
    sbom: dict[str, Any] = Field(
        default_factory=lambda: {"bomFormat": "CycloneDX", "components": []}
    )
    audit_events: list[dict[str, Any]] = Field(default_factory=list)


class ShadowTwinRequest(BaseModel):
    project_name: str
    compose_yaml: str


class PurpleTeamRequest(BaseModel):
    target_url: str
    dry_run: bool = True


@router.post("/security/gate")
def run_security_gate(body: SecurityGateRequest, _role: CreateRole) -> dict[str, Any]:
    path = Path(body.repo_path)
    if not path.is_dir():
        raise HTTPException(status_code=422, detail=f"Repository path not found: {body.repo_path}")
    res = SecurityGate().run(path, target_url=body.target_url)
    return {
        "passed": res.passed,
        "tools_executed": list(res.tools_executed),
        "finding_count": len(res.findings),
        "findings": [f.to_dict() for f in res.findings],
        "sarif": res.to_sarif(),
        "sbom": res.sbom,
    }


@router.post("/reports/bundle", status_code=201)
def build_evidence_bundle(body: BundleRequest, _role: CreateRole) -> dict[str, Any]:
    raw, s3_key = create_evidence_bundle(
        body.project_slug,
        sarif=body.sarif,
        sbom=body.sbom,
        audit_events=body.audit_events,
    )
    return {
        "project_slug": body.project_slug,
        "size_bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "s3_key": s3_key,
    }


@router.post("/shadow-twin/import", status_code=201)
def import_shadow_twin(body: ShadowTwinRequest, _role: CreateRole) -> dict[str, Any]:
    return import_compose_to_manifest(body.project_name, body.compose_yaml)


@router.post("/simulations/purple-team")
def run_purple_team(body: PurpleTeamRequest, _role: CreateRole) -> dict[str, Any]:
    if body.dry_run:
        return run_purple_team_replay(body.target_url, lambda _m, _u, _p: 403)

    def _http_probe(method: str, url: str, payload: str) -> int:
        data = payload.encode("utf-8") if payload else None
        req = urllib.request.Request(url, data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return int(resp.status)
        except urllib.error.HTTPError as exc:
            return int(exc.code)
        except Exception:
            return 0

    return run_purple_team_replay(body.target_url, _http_probe)
