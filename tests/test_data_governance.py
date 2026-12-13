"""Unit tests for workers.security.data_governance (PR 21.6)."""

from workers.security.data_governance import (
    DataAssetGovernance,
    DataClassification,
    DataGovernanceRegistry,
    DeletionRequirement,
    PrivacyLevel,
    RetentionPolicy,
    SourcePermission,
)


def _sample_asset(
    asset_id: str = "asset-1",
    classification: DataClassification = DataClassification.CONFIDENTIAL,
    privacy_level: PrivacyLevel = PrivacyLevel.PII,
    retention_days: int = 90,
    deletable: bool = True,
    requires_approval: bool = True,
) -> DataAssetGovernance:
    return DataAssetGovernance(
        asset_id=asset_id,
        classification=classification,
        privacy_level=privacy_level,
        source_permission=SourcePermission(
            source_id="crm-db",
            allowed_roles={"analyst", "admin"},
            allowed_actions={"read", "export"},
            allow_external_sharing=False,
        ),
        retention_policy=RetentionPolicy(
            retention_days=retention_days,
            auto_delete=True,
            archive_after_days=30,
        ),
        deletion_requirement=DeletionRequirement(
            deletable=deletable,
            requires_approval=requires_approval,
            grace_period_days=7,
            deletion_method="crypto_shred",
        ),
        tags={"domain": "customer"},
    )


def test_register_and_get_asset() -> None:
    registry = DataGovernanceRegistry()
    asset = _sample_asset()
    registry.register_asset(asset)

    fetched = registry.get_asset("asset-1")
    assert fetched is not None
    assert fetched.classification == DataClassification.CONFIDENTIAL
    assert fetched.privacy_level == PrivacyLevel.PII
    assert registry.get_asset("missing") is None


def test_check_access() -> None:
    registry = DataGovernanceRegistry()
    registry.register_asset(_sample_asset())

    assert registry.check_access("asset-1", "analyst", "read") is True
    assert registry.check_access("asset-1", "admin", "export") is True
    assert registry.check_access("asset-1", "guest", "read") is False
    assert registry.check_access("asset-1", "analyst", "delete") is False
    assert registry.check_access("unknown", "admin", "read") is False


def test_retention_expiration() -> None:
    registry = DataGovernanceRegistry()
    registry.register_asset(_sample_asset(retention_days=90))

    assert registry.is_expired("asset-1", 89) is False
    assert registry.is_expired("asset-1", 90) is True
    assert registry.is_expired("asset-1", 120) is True
    assert registry.is_expired("unknown", 100) is False


def test_deletion_requirements() -> None:
    registry = DataGovernanceRegistry()
    registry.register_asset(
        _sample_asset(asset_id="a-approval", deletable=True, requires_approval=True)
    )
    registry.register_asset(
        _sample_asset(asset_id="a-locked", deletable=False, requires_approval=False)
    )
    registry.register_asset(
        _sample_asset(asset_id="a-free", deletable=True, requires_approval=False)
    )

    assert registry.can_delete("a-approval", has_approval=False) is False
    assert registry.can_delete("a-approval", has_approval=True) is True
    assert registry.can_delete("a-locked", has_approval=True) is False
    assert registry.can_delete("a-free", has_approval=False) is True
    assert registry.can_delete("unknown", has_approval=True) is False


def test_list_by_classification() -> None:
    registry = DataGovernanceRegistry()
    registry.register_asset(
        _sample_asset(asset_id="pub-1", classification=DataClassification.PUBLIC)
    )
    registry.register_asset(
        _sample_asset(asset_id="res-1", classification=DataClassification.RESTRICTED)
    )
    registry.register_asset(
        _sample_asset(asset_id="res-2", classification=DataClassification.RESTRICTED)
    )

    restricted = registry.list_by_classification(DataClassification.RESTRICTED)
    assert [a.asset_id for a in restricted] == ["res-1", "res-2"]
    assert len(registry.list_by_classification(DataClassification.INTERNAL)) == 0
