"""Unit tests for HUMANITY ATLAS ethical data model and governance (PR 7.1)."""

from datetime import UTC, datetime, timedelta

from packages.humanity_atlas import (
    AccessDecision,
    AggregationRule,
    ConsentRecord,
    ConsentScope,
    DataAccessRequest,
    GeoResolution,
    GovernanceEnforcer,
    GovernancePolicy,
    RetentionPolicy,
    SensitiveCategory,
)


def _public_consent() -> ConsentRecord:
    return ConsentRecord(
        subject_scope=ConsentScope.PUBLIC_AGGREGATE,
        granted=True,
        purpose="regional coverage mapping",
    )


def test_allow_valid_public_aggregate_request() -> None:
    enforcer = GovernanceEnforcer()
    req = DataAccessRequest(
        dataset_id="public-clinics-2026",
        requested_fields=["county", "clinic_count"],
        geo_resolution=GeoResolution.COUNTY_DISTRICT,
        cell_count=25,
        consent=_public_consent(),
        data_age_days=30,
    )
    res = enforcer.evaluate_access(req)
    assert res.decision == AccessDecision.ALLOW
    assert res.re_identification_risk is False
    assert res.requires_suppression is False


def test_deny_prohibited_sensitive_category() -> None:
    enforcer = GovernanceEnforcer()
    req = DataAccessRequest(
        dataset_id="patient-intake",
        detected_sensitive_categories={SensitiveCategory.PII, SensitiveCategory.HEALTH_RECORD},
        geo_resolution=GeoResolution.CENSUS_TRACT,
        cell_count=50,
        consent=_public_consent(),
    )
    res = enforcer.evaluate_access(req)
    assert res.decision == AccessDecision.DENY
    assert any("Prohibited sensitive categories" in r for r in res.reasons)


def test_deny_disallowed_geo_resolution() -> None:
    policy = GovernancePolicy(
        allowed_geo_resolutions={GeoResolution.COUNTRY, GeoResolution.STATE_PROVINCE}
    )
    enforcer = GovernanceEnforcer(default_policy=policy)
    req = DataAccessRequest(
        dataset_id="tract-level",
        geo_resolution=GeoResolution.CENSUS_TRACT,
        cell_count=40,
        consent=_public_consent(),
    )
    res = enforcer.evaluate_access(req)
    assert res.decision == AccessDecision.DENY
    assert any("Geographic resolution" in r for r in res.reasons)


def test_deny_missing_or_expired_consent() -> None:
    enforcer = GovernanceEnforcer()
    now = datetime(2026, 12, 12, tzinfo=UTC)
    expired = ConsentRecord(
        subject_scope=ConsentScope.AUTHORIZED_RESEARCH,
        granted=True,
        purpose="study",
        expires_at=now - timedelta(days=1),
    )
    req = DataAccessRequest(
        dataset_id="research-slice",
        geo_resolution=GeoResolution.MUNICIPALITY,
        cell_count=20,
        consent=expired,
    )
    res = enforcer.evaluate_access(req, now=now)
    assert res.decision == AccessDecision.DENY
    assert any("Consent" in r for r in res.reasons)


def test_deny_retention_exceeded() -> None:
    policy = GovernancePolicy(retention=RetentionPolicy(max_retention_days=180))
    enforcer = GovernanceEnforcer(default_policy=policy)
    req = DataAccessRequest(
        dataset_id="stale-data",
        geo_resolution=GeoResolution.COUNTY_DISTRICT,
        cell_count=30,
        consent=_public_consent(),
        data_age_days=200,
    )
    res = enforcer.evaluate_access(req)
    assert res.decision == AccessDecision.DENY
    assert any("exceeds max retention" in r for r in res.reasons)


def test_redact_small_cell_with_suppression() -> None:
    enforcer = GovernanceEnforcer()
    req = DataAccessRequest(
        dataset_id="sparse-tract",
        geo_resolution=GeoResolution.CENSUS_TRACT,
        cell_count=3,
        consent=_public_consent(),
    )
    res = enforcer.evaluate_access(req)
    assert res.decision == AccessDecision.REDACT
    assert res.re_identification_risk is True
    assert res.requires_suppression is True


def test_deny_small_cell_without_suppression() -> None:
    policy = GovernancePolicy(
        aggregation=AggregationRule(min_cell_size=5, suppress_small_cells=False)
    )
    enforcer = GovernanceEnforcer(default_policy=policy)
    req = DataAccessRequest(
        dataset_id="sparse-tract",
        geo_resolution=GeoResolution.CENSUS_TRACT,
        cell_count=2,
        consent=_public_consent(),
    )
    res = enforcer.evaluate_access(req)
    assert res.decision == AccessDecision.DENY
    assert res.re_identification_risk is True
    assert res.requires_suppression is False


def test_minimize_fields() -> None:
    record = {"county": "King", "clinic_count": 12, "contact_email": "a@b.org"}
    minimized = GovernanceEnforcer.minimize_fields(record, {"county", "clinic_count"})
    assert minimized == {"county": "King", "clinic_count": 12}
