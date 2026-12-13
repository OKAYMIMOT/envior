"""Unit tests for PR 7.1: HUMANITY ATLAS ethical data model and governance."""

from datetime import datetime, timedelta, timezone

import pytest

from packages.humanity_atlas import (
    AggregationPolicy,
    ConsentRecord,
    ConsentScope,
    DataAccessAction,
    EthicalDataRecord,
    EthicalGovernanceEngine,
    GeographicResolution,
    GovernanceViolationError,
    PrivacyThreatModel,
    ReidentificationControl,
    RetentionPolicy,
)


def _now() -> datetime:
    return datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)


def _sample_record(**overrides) -> EthicalDataRecord:
    base = {
        "record_id": "rec-001",
        "geography_id": "CA-06-075",
        "resolution": GeographicResolution.COUNTY_DISTRICT,
        "population_size": 12000,
        "cell_count": 45,
        "consent_scope": ConsentScope.PUBLIC_AGGREGATE,
        "collected_at": _now() - timedelta(days=10),
        "attributes": {"food_pantries": 12, "unmet_need_index": 0.34},
    }
    base.update(overrides)
    return EthicalDataRecord(**base)


def test_valid_public_aggregate_record_passes():
    engine = EthicalGovernanceEngine()
    rec = _sample_record()
    result = engine.validate_record(rec, now=_now())
    assert result.suppressed is False
    assert result.attributes == {"food_pantries": 12, "unmet_need_index": 0.34}


def test_prohibited_sensitive_field_rejected():
    engine = EthicalGovernanceEngine()
    rec = _sample_record(attributes={"email": "user@example.com", "count": 15})
    with pytest.raises(GovernanceViolationError, match="Prohibited sensitive field"):
        engine.validate_record(rec, now=_now())


def test_geographic_resolution_limit_enforced():
    model = PrivacyThreatModel(
        reidentification=ReidentificationControl(
            max_granularity=GeographicResolution.MUNICIPALITY
        )
    )
    engine = EthicalGovernanceEngine(model)
    rec = _sample_record(resolution=GeographicResolution.CENSUS_TRACT)
    with pytest.raises(GovernanceViolationError, match="exceeds maximum allowed granularity"):
        engine.validate_record(rec, now=_now())


def test_retention_policy_enforced():
    model = PrivacyThreatModel(retention=RetentionPolicy(max_retention_days=30))
    engine = EthicalGovernanceEngine(model)
    rec = _sample_record(collected_at=_now() - timedelta(days=45))
    with pytest.raises(GovernanceViolationError, match="exceeds max retention"):
        engine.validate_record(rec, now=_now())


def test_small_cell_suppression_minimizes_attributes():
    engine = EthicalGovernanceEngine()
    rec = _sample_record(cell_count=4, population_size=1200)
    result = engine.validate_record(rec, now=_now())
    assert result.suppressed is True
    assert result.attributes == {}


def test_small_cell_raises_when_suppression_disabled():
    model = PrivacyThreatModel(
        aggregation=AggregationPolicy(min_cell_count=10, min_population_threshold=500),
        reidentification=ReidentificationControl(suppress_below_min_cell=False),
    )
    engine = EthicalGovernanceEngine(model)
    rec = _sample_record(cell_count=5, population_size=1000)
    with pytest.raises(GovernanceViolationError, match="k-anonymity thresholds"):
        engine.validate_record(rec, now=_now())


def test_non_public_scope_requires_active_matching_consent():
    engine = EthicalGovernanceEngine()
    rec = _sample_record(consent_scope=ConsentScope.AUTHORIZED_RESEARCH)

    with pytest.raises(GovernanceViolationError, match="Active consent required"):
        engine.validate_record(rec, consent=None, now=_now())

    expired_consent = ConsentRecord(
        consent_id="c-1",
        scope=ConsentScope.AUTHORIZED_RESEARCH,
        granted_by="org-alpha",
        granted_at=_now() - timedelta(days=60),
        expires_at=_now() - timedelta(days=1),
    )
    with pytest.raises(GovernanceViolationError, match="Active consent required"):
        engine.validate_record(rec, consent=expired_consent, now=_now())

    valid_consent = ConsentRecord(
        consent_id="c-2",
        scope=ConsentScope.AUTHORIZED_RESEARCH,
        granted_by="org-alpha",
        granted_at=_now() - timedelta(days=5),
        expires_at=_now() + timedelta(days=30),
    )
    result = engine.validate_record(rec, consent=valid_consent, now=_now())
    assert result.suppressed is False


def test_access_control_rules():
    engine = EthicalGovernanceEngine()
    assert engine.check_access(
        DataAccessAction.READ_AGGREGATE, ConsentScope.PUBLIC_AGGREGATE, now=_now()
    )
    assert engine.check_access(
        DataAccessAction.EXPORT_MAP, ConsentScope.PUBLIC_AGGREGATE, now=_now()
    )

    with pytest.raises(GovernanceViolationError, match="requires active consent"):
        engine.check_access(
            DataAccessAction.INGEST_SOURCE, ConsentScope.PUBLIC_AGGREGATE, now=_now()
        )

    consent = ConsentRecord(
        consent_id="c-3",
        scope=ConsentScope.COMMUNITY_REVIEW,
        granted_by="community-board",
        granted_at=_now() - timedelta(days=1),
    )
    assert engine.check_access(
        DataAccessAction.SUBMIT_FEEDBACK,
        ConsentScope.COMMUNITY_REVIEW,
        consent=consent,
        now=_now(),
    )
