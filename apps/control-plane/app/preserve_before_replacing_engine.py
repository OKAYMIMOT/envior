"""PR 1.9 — Preserve before replacing engine.

Enforces incremental refactoring, API contract preservation, database behavior
preservation, and compatibility-layer governance so working functionality is
never needlessly rewritten or removed.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


DESTRUCTIVE_DB_OPERATIONS = frozenset(
    {
        "DROP TABLE",
        "DROP COLUMN",
        "TRUNCATE",
        "ALTER COLUMN TYPE",
        "DROP CONSTRAINT",
    }
)


@dataclass
class PreservationViolation:
    code: str
    severity: str  # "critical" | "high" | "medium"
    rule: str
    message: str
    remediation: str


@dataclass
class PreservationEvaluation:
    evaluation_id: str
    proposal_title: str
    verdict: str  # "PRESERVE_PASS" | "REQUIRES_COMPAT_LAYER" | "BLOCKED_REWRITE_RISK"
    rewrite_ratio: float
    removed_endpoints: list[str]
    removed_features: list[str]
    destructive_db_ops: list[str]
    has_compatibility_layer: bool
    has_planned_migration: bool
    violations: list[dict[str, Any]]
    recommendations: list[str]
    created_at: str


@dataclass
class CompatibilityLayer:
    layer_id: str
    name: str
    legacy_contract: str
    target_contract: str
    migration_id: str | None
    sunset_policy: str
    status: str = "active"  # "active" | "retired"
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    retired_at: str | None = None


class PreserveBeforeReplacingEngine:
    """In-memory governance engine for PR 1.9 — Preserve before replacing."""

    def __init__(self) -> None:
        self._evaluations: list[PreservationEvaluation] = []
        self._compatibility_layers: dict[str, CompatibilityLayer] = {}
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        default_layer = CompatibilityLayer(
            layer_id="compat-legacy-v1-intake",
            name="Legacy Intake v1 Payload Adapter",
            legacy_contract="POST /api/v1/intake (legacy flat payload)",
            target_contract="POST /api/v2/intake (tenant-scoped envelope)",
            migration_id="mig-2026-01-intake-envelope",
            sunset_policy="Retire after 2 release cycles with 0 legacy callers",
            status="active",
        )
        self._compatibility_layers[default_layer.layer_id] = default_layer

    def evaluate_proposal(
        self,
        *,
        proposal_title: str,
        files_modified: int = 1,
        files_deleted: int = 0,
        total_module_files: int = 10,
        removed_endpoints: list[str] | None = None,
        removed_features: list[str] | None = None,
        db_operations: list[str] | None = None,
        has_compatibility_layer: bool = False,
        has_planned_migration: bool = False,
    ) -> dict[str, Any]:
        removed_endpoints = list(removed_endpoints or [])
        removed_features = list(removed_features or [])
        db_operations = list(db_operations or [])

        denominator = max(total_module_files, 1)
        rewrite_ratio = round((files_deleted + files_modified) / denominator, 3)

        destructive_ops: list[str] = []
        for op in db_operations:
            upper = op.strip().upper()
            for pattern in DESTRUCTIVE_DB_OPERATIONS:
                if pattern in upper:
                    destructive_ops.append(op)
                    break

        violations: list[PreservationViolation] = []
        recommendations: list[str] = []

        # Rule 1: Do not rewrite from scratch
        if files_deleted > 0 and (files_deleted / denominator) >= 0.4:
            violations.append(
                PreservationViolation(
                    code="REWRITE_FROM_SCRATCH_RISK",
                    severity="critical",
                    rule="Preserve before replacing",
                    message=(
                        f"Proposal deletes {files_deleted}/{denominator} module files "
                        f"({round(files_deleted / denominator * 100, 1)}%), indicating a "
                        "wholesale rewrite rather than targeted repair."
                    ),
                    remediation=(
                        "Split into incremental refactoring slices and preserve existing "
                        "working modules while migrating callers."
                    ),
                )
            )
            recommendations.append(
                "Break large replacement into incremental strangler-fig steps."
            )

        # Rule 2: Preserve API contracts
        if removed_endpoints and not has_compatibility_layer:
            violations.append(
                PreservationViolation(
                    code="API_CONTRACT_BREAK",
                    severity="high",
                    rule="Preserve API contracts",
                    message=(
                        f"Removing {len(removed_endpoints)} API endpoint(s) without a "
                        "compatibility layer breaks existing clients."
                    ),
                    remediation=(
                        "Add a compatibility adapter or deprecation shim before "
                        "removing legacy endpoints."
                    ),
                )
            )
            recommendations.append(
                "Register a compatibility layer for removed endpoints."
            )

        # Rule 3: Preserve database behavior unless planned migration exists
        if destructive_ops and not has_planned_migration:
            violations.append(
                PreservationViolation(
                    code="UNPLANNED_DESTRUCTIVE_DB_CHANGE",
                    severity="critical",
                    rule="Preserve database behavior",
                    message=(
                        f"Detected destructive DB operation(s) ({', '.join(destructive_ops)}) "
                        "without a planned versioned migration."
                    ),
                    remediation=(
                        "Create a versioned expand-and-contract migration with a verified "
                        "rollback plan before altering schema."
                    ),
                )
            )
            recommendations.append(
                "Attach a planned versioned migration with rollback verification."
            )

        # Rule 4: Do not remove functioning features merely for cleaner architecture
        if removed_features and not has_compatibility_layer:
            violations.append(
                PreservationViolation(
                    code="FUNCTIONING_FEATURE_REMOVAL",
                    severity="high",
                    rule="Do not remove functioning features",
                    message=(
                        f"Proposal removes functioning feature(s): {', '.join(removed_features)} "
                        "without a compatibility fallback."
                    ),
                    remediation=(
                        "Preserve existing feature behavior behind a compatibility layer "
                        "until replacement parity is verified."
                    ),
                )
            )
            recommendations.append(
                "Maintain feature parity via a compatibility layer or feature flag."
            )

        severities = {v.severity for v in violations}
        if "critical" in severities:
            verdict = "BLOCKED_REWRITE_RISK"
        elif "high" in severities:
            verdict = "REQUIRES_COMPAT_LAYER"
        else:
            verdict = "PRESERVE_PASS"
            recommendations.append(
                "Targeted change preserves API contracts, DB behavior, and working features."
            )

        record = PreservationEvaluation(
            evaluation_id=f"pres-{uuid.uuid4().hex[:10]}",
            proposal_title=proposal_title,
            verdict=verdict,
            rewrite_ratio=rewrite_ratio,
            removed_endpoints=removed_endpoints,
            removed_features=removed_features,
            destructive_db_ops=destructive_ops,
            has_compatibility_layer=has_compatibility_layer,
            has_planned_migration=has_planned_migration,
            violations=[asdict(v) for v in violations],
            recommendations=recommendations,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._evaluations.insert(0, record)
        return asdict(record)

    def list_evaluations(self, limit: int = 50) -> list[dict[str, Any]]:
        return [asdict(e) for e in self._evaluations[:limit]]

    def register_compatibility_layer(
        self,
        *,
        name: str,
        legacy_contract: str,
        target_contract: str,
        migration_id: str | None = None,
        sunset_policy: str = "Retire after verified zero legacy traffic",
    ) -> dict[str, Any]:
        layer = CompatibilityLayer(
            layer_id=f"compat-{uuid.uuid4().hex[:8]}",
            name=name,
            legacy_contract=legacy_contract,
            target_contract=target_contract,
            migration_id=migration_id,
            sunset_policy=sunset_policy,
            status="active",
        )
        self._compatibility_layers[layer.layer_id] = layer
        return asdict(layer)

    def list_compatibility_layers(self) -> list[dict[str, Any]]:
        return [asdict(layer) for layer in self._compatibility_layers.values()]

    def retire_compatibility_layer(
        self, layer_id: str, *, migration_verified: bool
    ) -> dict[str, Any]:
        layer = self._compatibility_layers.get(layer_id)
        if layer is None:
            raise KeyError(f"Compatibility layer not found: {layer_id}")
        if not migration_verified:
            raise ValueError(
                "Cannot retire compatibility layer without migration_verified=True"
            )
        layer.status = "retired"
        layer.retired_at = datetime.now(timezone.utc).isoformat()
        return asdict(layer)

    def summary(self) -> dict[str, Any]:
        total = len(self._evaluations)
        passed = sum(1 for e in self._evaluations if e.verdict == "PRESERVE_PASS")
        requires_compat = sum(
            1 for e in self._evaluations if e.verdict == "REQUIRES_COMPAT_LAYER"
        )
        blocked = sum(
            1 for e in self._evaluations if e.verdict == "BLOCKED_REWRITE_RISK"
        )
        active_layers = sum(
            1 for layer in self._compatibility_layers.values() if layer.status == "active"
        )
        return {
            "pr_code": "PR 1.9",
            "title": "Preserve before replacing",
            "total_evaluations": total,
            "passed_evaluations": passed,
            "requires_compat_layer": requires_compat,
            "blocked_rewrite_risks": blocked,
            "pass_rate": round((passed / total) * 100, 1) if total else 100.0,
            "active_compatibility_layers": active_layers,
            "total_compatibility_layers": len(self._compatibility_layers),
            "principles": [
                "Prefer targeted repair and incremental refactoring",
                "Preserve API contracts and database behavior unless a planned migration explicitly changes them",
                "Do not rewrite the application from scratch",
                "Do not remove functioning features merely because a new architecture is cleaner",
                "Add compatibility layers or migrations when necessary",
            ],
        }


preserve_before_replacing_engine = PreserveBeforeReplacingEngine()
