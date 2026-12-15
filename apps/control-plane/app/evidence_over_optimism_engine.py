"""PR 1.11 — Evidence over optimism governance engine.

Enforces the Harborlight / ENVIOR operating principle:
- A passing unit test does not prove an end-to-end workflow.
- A configured service does not prove successful delivery.
- A backup script does not prove recoverability.
- An export endpoint does not prove continuous immutable audit replication.
- A UI control does not prove its action works.
- Record exactly what was tested, where it ran, and what remains unverified.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

VALID_STATUSES = (
    "not_implemented",
    "implemented",
    "simulated",
    "tested",
    "verified",
    "blocked",
    "production_ready",
)

ANTI_OPTIMISM_RULES: list[dict[str, Any]] = [
    {
        "rule_id": "unit_test_vs_e2e",
        "claim_domain": "e2e_workflow",
        "insufficient_proof": "unit_test",
        "required_proof": "e2e_workflow_run",
        "principle": "A passing unit test does not prove an end-to-end workflow.",
        "max_status_without_required_proof": "tested",
    },
    {
        "rule_id": "configured_vs_delivered",
        "claim_domain": "service_delivery",
        "insufficient_proof": "service_config",
        "required_proof": "provider_delivery_confirmation",
        "principle": "A configured service does not prove successful delivery.",
        "max_status_without_required_proof": "implemented",
    },
    {
        "rule_id": "backup_script_vs_restore",
        "claim_domain": "disaster_recovery",
        "insufficient_proof": "backup_script",
        "required_proof": "isolated_restore_verification",
        "principle": "A backup script does not prove recoverability.",
        "max_status_without_required_proof": "implemented",
    },
    {
        "rule_id": "export_vs_immutable_replication",
        "claim_domain": "audit_replication",
        "insufficient_proof": "export_endpoint",
        "required_proof": "continuous_replication_checkpoint",
        "principle": "An export endpoint does not prove continuous immutable audit replication.",
        "max_status_without_required_proof": "implemented",
    },
    {
        "rule_id": "ui_control_vs_action",
        "claim_domain": "ui_action",
        "insufficient_proof": "ui_control_rendered",
        "required_proof": "browser_action_verification",
        "principle": "A UI control does not prove its action works.",
        "max_status_without_required_proof": "implemented",
    },
]

_RULES_BY_DOMAIN = {rule["claim_domain"]: rule for rule in ANTI_OPTIMISM_RULES}
_STATUS_RANK = {
    "not_implemented": 0,
    "blocked": 1,
    "implemented": 2,
    "simulated": 3,
    "tested": 4,
    "verified": 5,
    "production_ready": 6,
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EvidenceOverOptimismEngine:
    """Evaluates claims against anti-optimism rules and maintains an evidence ledger."""

    def __init__(self) -> None:
        self._records: list[dict[str, Any]] = []
        self._seed_baseline_records()

    def _seed_baseline_records(self) -> None:
        self._records = [
            {
                "record_id": "ev-baseline-e2e",
                "feature": "Donation intake to inventory conversion",
                "claim_domain": "e2e_workflow",
                "claimed_status": "verified",
                "effective_status": "tested",
                "downgraded": True,
                "provided_proofs": ["unit_test"],
                "missing_proofs": ["e2e_workflow_run"],
                "what_was_tested": "pytest unit tests for donation intake and inventory conversion",
                "where_it_ran": "local-pytest-sqlite",
                "unverified_gaps": [
                    "Full PostgreSQL end-to-end workflow with signed MovingOn webhook delivery"
                ],
                "violated_rule_ids": ["unit_test_vs_e2e"],
                "recorded_by": "system",
                "recorded_at": _utc_now(),
            },
            {
                "record_id": "ev-baseline-dr",
                "feature": "Encrypted S3 backup and restore",
                "claim_domain": "disaster_recovery",
                "claimed_status": "verified",
                "effective_status": "implemented",
                "downgraded": True,
                "provided_proofs": ["backup_script"],
                "missing_proofs": ["isolated_restore_verification"],
                "what_was_tested": "Backup script syntax and dry-run configuration",
                "where_it_ran": "ci-runner",
                "unverified_gaps": [
                    "Restore into disposable PostgreSQL instance with checksum and tenant audit verification"
                ],
                "violated_rule_ids": ["backup_script_vs_restore"],
                "recorded_by": "system",
                "recorded_at": _utc_now(),
            },
        ]

    def list_rules(self) -> list[dict[str, Any]]:
        return [dict(rule) for rule in ANTI_OPTIMISM_RULES]

    def evaluate_claim(
        self,
        *,
        feature: str,
        claim_domain: str,
        claimed_status: str,
        provided_proofs: list[str],
        what_was_tested: str,
        where_it_ran: str,
        unverified_gaps: list[str] | None = None,
    ) -> dict[str, Any]:
        if claimed_status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid claimed_status '{claimed_status}'. Must be one of: {', '.join(VALID_STATUSES)}"
            )
        if not feature.strip():
            raise ValueError("feature must not be empty")
        if not what_was_tested.strip():
            raise ValueError("what_was_tested must not be empty")
        if not where_it_ran.strip():
            raise ValueError("where_it_ran must not be empty")

        normalized_proofs = sorted({p.strip() for p in provided_proofs if p.strip()})
        gaps = [g.strip() for g in (unverified_gaps or []) if g.strip()]

        rule = _RULES_BY_DOMAIN.get(claim_domain)
        violated_rule_ids: list[str] = []
        missing_proofs: list[str] = []
        effective_status = claimed_status
        reasons: list[str] = []

        if rule is not None:
            req_proof = rule["required_proof"]
            max_status = rule["max_status_without_required_proof"]
            if req_proof not in normalized_proofs:
                missing_proofs.append(req_proof)
                if _STATUS_RANK[claimed_status] > _STATUS_RANK[max_status]:
                    effective_status = max_status
                    violated_rule_ids.append(rule["rule_id"])
                    reasons.append(
                        f"{rule['principle']} Required proof '{req_proof}' is missing; "
                        f"downgraded from '{claimed_status}' to '{effective_status}'."
                    )

        # Production-ready always requires zero unverified gaps
        if effective_status == "production_ready" and gaps:
            effective_status = "verified"
            reasons.append(
                "Cannot claim 'production_ready' while unverified_gaps remain; downgraded to 'verified'."
            )

        downgraded = effective_status != claimed_status
        return {
            "feature": feature.strip(),
            "claim_domain": claim_domain,
            "claimed_status": claimed_status,
            "effective_status": effective_status,
            "downgraded": downgraded,
            "provided_proofs": normalized_proofs,
            "missing_proofs": missing_proofs,
            "violated_rule_ids": violated_rule_ids,
            "reasons": reasons,
            "what_was_tested": what_was_tested.strip(),
            "where_it_ran": where_it_ran.strip(),
            "unverified_gaps": gaps,
        }

    def record_evidence(
        self,
        *,
        feature: str,
        claim_domain: str,
        claimed_status: str,
        provided_proofs: list[str],
        what_was_tested: str,
        where_it_ran: str,
        unverified_gaps: list[str] | None = None,
        recorded_by: str = "engineer",
    ) -> dict[str, Any]:
        evaluation = self.evaluate_claim(
            feature=feature,
            claim_domain=claim_domain,
            claimed_status=claimed_status,
            provided_proofs=provided_proofs,
            what_was_tested=what_was_tested,
            where_it_ran=where_it_ran,
            unverified_gaps=unverified_gaps,
        )
        record = {
            "record_id": f"ev-{uuid4().hex[:10]}",
            **evaluation,
            "recorded_by": recorded_by,
            "recorded_at": _utc_now(),
        }
        self._records.insert(0, record)
        return record

    def list_records(self) -> list[dict[str, Any]]:
        return list(self._records)

    def summary(self) -> dict[str, Any]:
        total = len(self._records)
        downgraded_count = sum(1 for r in self._records if r["downgraded"])
        verified_count = sum(
            1
            for r in self._records
            if r["effective_status"] in ("verified", "production_ready")
        )
        total_unverified_gaps = sum(len(r["unverified_gaps"]) for r in self._records)
        status_counts: dict[str, int] = {}
        for r in self._records:
            st = r["effective_status"]
            status_counts[st] = status_counts.get(st, 0) + 1

        return {
            "principle": "Evidence over optimism",
            "total_records": total,
            "verified_or_ready_count": verified_count,
            "optimism_downgraded_count": downgraded_count,
            "total_unverified_gaps": total_unverified_gaps,
            "status_counts": status_counts,
            "rules": self.list_rules(),
            "records": self.list_records(),
        }


evidence_over_optimism_engine = EvidenceOverOptimismEngine()
