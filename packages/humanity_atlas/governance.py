"""Ethical data model, privacy threat model, and governance enforcement for HUMANITY ATLAS."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class GovernanceViolationError(ValueError):
    """Raised when data or access violates the privacy threat model or governance rules."""


class GeographicResolution(str, Enum):
    """Supported aggregate geographic resolutions ordered from coarsest to finest."""

    COUNTRY = "country"
    STATE_PROVINCE = "state_province"
    COUNTY_DISTRICT = "county_district"
    MUNICIPALITY = "municipality"
    POSTAL_PREFIX = "postal_prefix"
    CENSUS_TRACT = "census_tract"


_RESOLUTION_RANK: dict[GeographicResolution, int] = {
    GeographicResolution.COUNTRY: 0,
    GeographicResolution.STATE_PROVINCE: 1,
    GeographicResolution.COUNTY_DISTRICT: 2,
    GeographicResolution.MUNICIPALITY: 3,
    GeographicResolution.POSTAL_PREFIX: 4,
    GeographicResolution.CENSUS_TRACT: 5,
}


class ConsentScope(str, Enum):
    """Authorized consent scopes for aggregate data usage."""

    PUBLIC_AGGREGATE = "public_aggregate"
    AUTHORIZED_RESEARCH = "authorized_research"
    COMMUNITY_REVIEW = "community_review"
    RESTRICTED_INTERNAL = "restricted_internal"


class SensitiveCategory(str, Enum):
    """Prohibited sensitive data categories."""

    PERSONAL_IDENTIFIER = "personal_identifier"
    EXACT_COORDINATES = "exact_coordinates"
    BIOMETRIC_HEALTH_RECORD = "biometric_health_record"
    FINANCIAL_ACCOUNT = "financial_account"
    LEGAL_STATUS = "legal_status"
    MINOR_RECORD = "minor_record"


class DataAccessAction(str, Enum):
    """Actions subject to governance access control."""

    READ_AGGREGATE = "read_aggregate"
    INGEST_SOURCE = "ingest_source"
    EXPORT_MAP = "export_map"
    SUBMIT_FEEDBACK = "submit_feedback"


DEFAULT_PROHIBITED_FIELDS: frozenset[str] = frozenset(
    {
        "ssn",
        "social_security_number",
        "email",
        "phone",
        "phone_number",
        "full_name",
        "first_name",
        "last_name",
        "street_address",
        "exact_lat",
        "exact_lon",
        "latitude",
        "longitude",
        "dob",
        "date_of_birth",
        "ip_address",
        "passport_number",
    }
)


class AggregationPolicy(BaseModel):
    """K-anonymity and population thresholds for aggregate records."""

    min_cell_count: int = Field(default=10, ge=5)
    min_population_threshold: int = Field(default=500, ge=100)
    allow_small_cell_suppression: bool = True
    noise_epsilon: float | None = Field(default=None, gt=0.0)


class RetentionPolicy(BaseModel):
    """Data retention and periodic review constraints."""

    max_retention_days: int = Field(default=365, ge=1, le=3650)
    auto_purge_enabled: bool = True
    require_periodic_review_days: int = Field(default=90, ge=1)


class ConsentRecord(BaseModel):
    """Explicit consent record for non-public or feedback data."""

    consent_id: str = Field(min_length=1)
    scope: ConsentScope
    granted_by: str = Field(min_length=1)
    granted_at: datetime
    expires_at: datetime | None = None
    revocable: bool = True
    revoked: bool = False

    def is_active(self, now: datetime | None = None) -> bool:
        """Return True if consent is not revoked and not expired."""
        if self.revoked:
            return False
        current = now or datetime.now(timezone.utc)
        if self.expires_at is not None and current >= self.expires_at:
            return False
        return True


class ReidentificationControl(BaseModel):
    """Controls preventing re-identification of individuals."""

    max_granularity: GeographicResolution = GeographicResolution.CENSUS_TRACT
    prohibited_categories: set[SensitiveCategory] = Field(
        default_factory=lambda: set(SensitiveCategory)
    )
    strip_direct_identifiers: bool = True
    suppress_below_min_cell: bool = True


class PrivacyThreatModel(BaseModel):
    """Canonical privacy threat model for HUMANITY ATLAS."""

    model_id: str = Field(default="humanity-atlas-ptm-v1", min_length=1)
    version: str = Field(default="1.0.0", min_length=1)
    aggregation: AggregationPolicy = Field(default_factory=AggregationPolicy)
    retention: RetentionPolicy = Field(default_factory=RetentionPolicy)
    reidentification: ReidentificationControl = Field(
        default_factory=ReidentificationControl
    )
    prohibited_fields: set[str] = Field(
        default_factory=lambda: set(DEFAULT_PROHIBITED_FIELDS)
    )


class EthicalDataRecord(BaseModel):
    """Minimized, aggregate-only record for needs and resource mapping."""

    record_id: str = Field(min_length=1)
    geography_id: str = Field(min_length=1)
    resolution: GeographicResolution
    population_size: int = Field(ge=0)
    cell_count: int = Field(ge=0)
    consent_scope: ConsentScope = ConsentScope.PUBLIC_AGGREGATE
    collected_at: datetime
    attributes: dict[str, Any] = Field(default_factory=dict)
    suppressed: bool = False


class EthicalGovernanceEngine:
    """Enforces privacy threat model, minimization, consent, and access rules."""

    def __init__(self, threat_model: PrivacyThreatModel | None = None) -> None:
        self.threat_model = threat_model or PrivacyThreatModel()

    def validate_record(
        self,
        record: EthicalDataRecord,
        consent: ConsentRecord | None = None,
        now: datetime | None = None,
    ) -> EthicalDataRecord:
        """Validate an aggregate record against all governance rules.

        Returns a (possibly suppressed) EthicalDataRecord if valid, or raises
        GovernanceViolationError on policy violation.
        """
        current = now or datetime.now(timezone.utc)

        # 1. Sensitive-data prohibitions
        lowered_prohibited = {f.lower() for f in self.threat_model.prohibited_fields}
        for key in record.attributes:
            if key.lower() in lowered_prohibited:
                raise GovernanceViolationError(
                    f"Prohibited sensitive field '{key}' detected in record '{record.record_id}'."
                )

        # 2. Geographic resolution control
        max_rank = _RESOLUTION_RANK[self.threat_model.reidentification.max_granularity]
        rec_rank = _RESOLUTION_RANK[record.resolution]
        if rec_rank > max_rank:
            raise GovernanceViolationError(
                f"Resolution '{record.resolution.value}' exceeds maximum allowed granularity "
                f"'{self.threat_model.reidentification.max_granularity.value}'."
            )

        # 3. Retention policy
        age_days = (current - record.collected_at).days
        if age_days > self.threat_model.retention.max_retention_days:
            raise GovernanceViolationError(
                f"Record '{record.record_id}' age ({age_days}d) exceeds max retention "
                f"({self.threat_model.retention.max_retention_days}d)."
            )

        # 4. Consent enforcement for non-public scopes
        if record.consent_scope != ConsentScope.PUBLIC_AGGREGATE:
            if consent is None or not consent.is_active(now=current):
                raise GovernanceViolationError(
                    f"Active consent required for scope '{record.consent_scope.value}'."
                )
            if consent.scope != record.consent_scope:
                raise GovernanceViolationError(
                    f"Consent scope '{consent.scope.value}' does not match record scope "
                    f"'{record.consent_scope.value}'."
                )

        # 5. Re-identification / small-cell suppression
        agg = self.threat_model.aggregation
        below_cell = record.cell_count < agg.min_cell_count
        below_pop = record.population_size < agg.min_population_threshold
        if below_cell or below_pop:
            if self.threat_model.reidentification.suppress_below_min_cell:
                return record.model_copy(update={"attributes": {}, "suppressed": True})
            raise GovernanceViolationError(
                f"Record '{record.record_id}' violates k-anonymity thresholds "
                f"(cell_count={record.cell_count}, population={record.population_size})."
            )

        return record

    def check_access(
        self,
        action: DataAccessAction,
        scope: ConsentScope,
        consent: ConsentRecord | None = None,
        now: datetime | None = None,
    ) -> bool:
        """Enforce data access rules for a given action and consent scope."""
        if scope == ConsentScope.PUBLIC_AGGREGATE and action in {
            DataAccessAction.READ_AGGREGATE,
            DataAccessAction.EXPORT_MAP,
        }:
            return True

        if consent is None or not consent.is_active(now=now):
            raise GovernanceViolationError(
                f"Action '{action.value}' on scope '{scope.value}' requires active consent."
            )
        if consent.scope != scope:
            raise GovernanceViolationError(
                f"Consent scope '{consent.scope.value}' does not authorize '{scope.value}'."
            )
        return True
