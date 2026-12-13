"""Ethical data model and governance controls for HUMANITY ATLAS (PR 7.1)."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class GeoResolution(StrEnum):
    """Permitted aggregate geographic resolutions (no individual/street-level)."""

    COUNTRY = "country"
    STATE_PROVINCE = "state_province"
    COUNTY_DISTRICT = "county_district"
    MUNICIPALITY = "municipality"
    CENSUS_TRACT = "census_tract"
    POSTAL_PREFIX = "postal_prefix"


class ConsentScope(StrEnum):
    """Consent scopes for data access."""

    PUBLIC_AGGREGATE = "public_aggregate"
    AUTHORIZED_RESEARCH = "authorized_research"
    COMMUNITY_FEEDBACK = "community_feedback"
    NONE = "none"


class SensitiveCategory(StrEnum):
    """Prohibited sensitive data categories."""

    PII = "pii"
    HEALTH_RECORD = "health_record"
    BIOMETRIC = "biometric"
    FINANCIAL_ACCOUNT = "financial_account"
    IMMIGRATION_STATUS = "immigration_status"
    EXACT_HOME_ADDRESS = "exact_home_address"
    MINOR_IDENTITY = "minor_identity"


class AccessDecision(StrEnum):
    """Outcome of governance access evaluation."""

    ALLOW = "allow"
    DENY = "deny"
    REDACT = "redact"


class RetentionPolicy(BaseModel):
    """Data retention and purge rules."""

    max_retention_days: int = Field(default=365, ge=1)
    auto_purge_enabled: bool = True
    require_anonymization_after_days: int | None = Field(default=90, ge=1)


class AggregationRule(BaseModel):
    """Minimum aggregation and re-identification controls."""

    min_cell_size: int = Field(default=5, ge=2)
    suppress_small_cells: bool = True
    min_geo_resolution: GeoResolution = GeoResolution.CENSUS_TRACT


class ConsentRecord(BaseModel):
    """Consent metadata for a dataset or feedback submission."""

    subject_scope: ConsentScope
    granted: bool
    purpose: str
    expires_at: datetime | None = None

    def is_valid(self, now: datetime | None = None) -> bool:
        """Return True if consent is granted and not expired."""
        if not self.granted or self.subject_scope == ConsentScope.NONE:
            return False
        if self.expires_at is not None:
            ref = now or datetime.now(UTC)
            if self.expires_at <= ref:
                return False
        return True


class GovernancePolicy(BaseModel):
    """Master ethical data governance policy."""

    aggregation: AggregationRule = Field(default_factory=AggregationRule)
    retention: RetentionPolicy = Field(default_factory=RetentionPolicy)
    prohibited_categories: set[SensitiveCategory] = Field(
        default_factory=lambda: set(SensitiveCategory)
    )
    allowed_geo_resolutions: set[GeoResolution] = Field(
        default_factory=lambda: set(GeoResolution)
    )
    require_consent_for_non_public: bool = True


class DataAccessRequest(BaseModel):
    """Request to access or publish a dataset slice."""

    dataset_id: str
    requested_fields: list[str] = Field(default_factory=list)
    detected_sensitive_categories: set[SensitiveCategory] = Field(default_factory=set)
    geo_resolution: GeoResolution
    cell_count: int = Field(ge=0)
    consent: ConsentRecord | None = None
    data_age_days: int = Field(default=0, ge=0)


class GovernanceEvaluation(BaseModel):
    """Result of evaluating a DataAccessRequest against a GovernancePolicy."""

    decision: AccessDecision
    reasons: list[str] = Field(default_factory=list)
    re_identification_risk: bool = False
    requires_suppression: bool = False


class GovernanceEnforcer:
    """Enforces privacy threat model, minimization, and data access rules."""

    def __init__(self, default_policy: GovernancePolicy | None = None) -> None:
        self.default_policy = default_policy or GovernancePolicy()

    def evaluate_access(
        self,
        request: DataAccessRequest,
        policy: GovernancePolicy | None = None,
        now: datetime | None = None,
    ) -> GovernanceEvaluation:
        """Evaluate a data access request against ethical governance rules."""
        active_policy = policy or self.default_policy
        reasons: list[str] = []
        re_id_risk = False
        requires_suppression = False

        # 1. Sensitive-data prohibitions
        prohibited_hits = (
            request.detected_sensitive_categories & active_policy.prohibited_categories
        )
        if prohibited_hits:
            names = ", ".join(sorted(c.value for c in prohibited_hits))
            reasons.append(f"Prohibited sensitive categories detected: {names}")

        # 2. Geographic resolution controls
        if request.geo_resolution not in active_policy.allowed_geo_resolutions:
            reasons.append(
                f"Geographic resolution '{request.geo_resolution.value}' is not permitted"
            )

        # 3. Consent enforcement for non-public scopes
        if active_policy.require_consent_for_non_public:
            if request.consent is None:
                reasons.append("Missing consent record")
            elif request.consent.subject_scope != ConsentScope.PUBLIC_AGGREGATE:
                if not request.consent.is_valid(now=now):
                    reasons.append("Consent is not granted or has expired")
            elif not request.consent.granted:
                reasons.append("Public aggregate consent is not granted")

        # 4. Retention enforcement
        if request.data_age_days > active_policy.retention.max_retention_days:
            reasons.append(
                f"Data age ({request.data_age_days}d) exceeds max retention "
                f"({active_policy.retention.max_retention_days}d)"
            )

        if reasons:
            return GovernanceEvaluation(
                decision=AccessDecision.DENY,
                reasons=reasons,
                re_identification_risk=re_id_risk,
                requires_suppression=requires_suppression,
            )

        # 5. Aggregation / re-identification controls
        if request.cell_count < active_policy.aggregation.min_cell_size:
            re_id_risk = True
            if active_policy.aggregation.suppress_small_cells:
                requires_suppression = True
                return GovernanceEvaluation(
                    decision=AccessDecision.REDACT,
                    reasons=[
                        f"Cell count ({request.cell_count}) below minimum "
                        f"({active_policy.aggregation.min_cell_size}); suppression required"
                    ],
                    re_identification_risk=True,
                    requires_suppression=True,
                )
            return GovernanceEvaluation(
                decision=AccessDecision.DENY,
                reasons=[
                    f"Cell count ({request.cell_count}) below minimum "
                    f"({active_policy.aggregation.min_cell_size}); re-identification risk"
                ],
                re_identification_risk=True,
                requires_suppression=False,
            )

        return GovernanceEvaluation(
            decision=AccessDecision.ALLOW,
            reasons=["All governance checks passed"],
            re_identification_risk=False,
            requires_suppression=False,
        )

    @staticmethod
    def minimize_fields(record: dict[str, Any], allowed_fields: set[str]) -> dict[str, Any]:
        """Return a minimized copy of record containing only allowed_fields."""
        return {k: v for k, v in record.items() if k in allowed_fields}
