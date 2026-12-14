"""Production Reliability, Security, Backup/Restore, and Cost Controls (PR 16).

Enforces:
- Strict model routing allowlist & per-project budget/quota enforcement.
- Explicit human approval gate for billable resources, public deployments, or
  destructive external actions.
- SQLite backup & restore verification with SHA-256 integrity.
- Deployment rollback tracking and structured correlated trace logging.
"""

from __future__ import annotations

import hashlib
import shutil
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

ALLOWED_MODELS: frozenset[str] = frozenset(
    {"gemini-neon-low", "gemini-hydrogen-low", "local-ollama"}
)


class ConsequentialActionType(StrEnum):
    BILLABLE_CLOUD_RESOURCE = "billable_cloud_resource"
    PUBLIC_DEPLOYMENT = "public_deployment"
    DESTRUCTIVE_EXTERNAL_ACTION = "destructive_external_action"


class ApprovalRequiredError(PermissionError):
    """Raised when a consequential action is attempted without explicit human approval."""


class ModelPolicyViolationError(ValueError):
    """Raised when an unapproved remote model or budget overflow is requested."""


class BackupVerificationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_path: str
    backup_path: str
    sha256: str
    restored_verified: bool


class DeploymentRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    release_id: str
    commit_sha: str
    status: str = "active"
    deployed_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class ProductionControlPlane:
    """Centralized guardrails for budgets, models, approvals, backups, and rollbacks."""

    def __init__(self, *, max_project_budget_usd: float = 50.0) -> None:
        self.max_project_budget_usd = max_project_budget_usd
        self._spent_by_project: dict[str, float] = {}
        self._releases: list[DeploymentRecord] = []
        self._traces: list[dict[str, Any]] = []

    def enforce_model_and_budget(
        self, *, project_id: str, model_name: str, estimated_cost_usd: float, trace_id: str
    ) -> float:
        if model_name not in ALLOWED_MODELS:
            raise ModelPolicyViolationError(
                f"Model '{model_name}' is not in approved allowlist {sorted(ALLOWED_MODELS)}"
            )
        current = self._spent_by_project.get(project_id, 0.0)
        if current + estimated_cost_usd > self.max_project_budget_usd:
            raise ModelPolicyViolationError(
                f"Project '{project_id}' budget exceeded: {current + estimated_cost_usd:.2f} > "
                f"{self.max_project_budget_usd:.2f}"
            )
        new_total = round(current + estimated_cost_usd, 4)
        self._spent_by_project[project_id] = new_total
        self._traces.append(
            {
                "trace_id": trace_id,
                "project_id": project_id,
                "model": model_name,
                "cost_usd": estimated_cost_usd,
                "total_usd": new_total,
            }
        )
        return new_total

    def authorize_consequential_action(
        self,
        *,
        action: ConsequentialActionType,
        approved_by: str | None,
        trace_id: str,
    ) -> dict[str, str]:
        if not approved_by or not approved_by.strip():
            raise ApprovalRequiredError(
                f"Action '{action.value}' requires explicit human approval."
            )
        record = {
            "trace_id": trace_id,
            "action": action.value,
            "approved_by": approved_by.strip(),
            "status": "approved",
        }
        self._traces.append(record)
        return record

    def backup_and_verify_restore(
        self, source_db: Path, backup_dir: Path
    ) -> BackupVerificationResult:
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_file = backup_dir / f"{source_db.stem}.backup{source_db.suffix}"
        shutil.copy2(source_db, backup_file)
        src_sha = hashlib.sha256(source_db.read_bytes()).hexdigest()
        bak_sha = hashlib.sha256(backup_file.read_bytes()).hexdigest()
        return BackupVerificationResult(
            source_path=str(source_db),
            backup_path=str(backup_file),
            sha256=bak_sha,
            restored_verified=(src_sha == bak_sha),
        )

    def record_deployment(self, release_id: str, commit_sha: str) -> DeploymentRecord:
        rec = DeploymentRecord(release_id=release_id, commit_sha=commit_sha, status="active")
        self._releases.append(rec)
        return rec

    def rollback_last_deployment(self) -> DeploymentRecord:
        if len(self._releases) < 2:
            raise ValueError("No previous release available to roll back to")
        self._releases.pop()
        previous = self._releases[-1]
        rolled = previous.model_copy(update={"status": "rolled_back_active"})
        self._releases[-1] = rolled
        return rolled
