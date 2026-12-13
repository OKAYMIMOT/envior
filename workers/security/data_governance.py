"""Data governance tracking for classification, source permissions, retention, privacy, and deletion."""

from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional, Set

from pydantic import BaseModel, Field


class DataClassification(str, Enum):
    """Sensitivity classification of a data asset."""

    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class PrivacyLevel(str, Enum):
    """Privacy categorization for personal or sensitive data."""

    NONE = "none"
    ANONYMIZED = "anonymized"
    PSEUDONYMIZED = "pseudonymized"
    PII = "pii"
    SENSITIVE_PII = "sensitive_pii"


class SourcePermission(BaseModel):
    """Access permissions tied to a data source."""

    source_id: str
    allowed_roles: Set[str] = Field(default_factory=set)
    allowed_actions: Set[str] = Field(default_factory=lambda: {"read"})
    allow_external_sharing: bool = False


class RetentionPolicy(BaseModel):
    """Retention and archival rules for a data asset."""

    retention_days: int = Field(ge=0)
    auto_delete: bool = False
    archive_after_days: Optional[int] = Field(default=None, ge=0)


class DeletionRequirement(BaseModel):
    """Deletion constraints and method for a data asset."""

    deletable: bool = True
    requires_approval: bool = False
    grace_period_days: int = Field(default=0, ge=0)
    deletion_method: str = "soft_delete"


class DataAssetGovernance(BaseModel):
    """Complete governance metadata for a tracked data asset."""

    asset_id: str
    classification: DataClassification
    privacy_level: PrivacyLevel = PrivacyLevel.NONE
    source_permission: SourcePermission
    retention_policy: RetentionPolicy
    deletion_requirement: DeletionRequirement = Field(default_factory=DeletionRequirement)
    tags: Dict[str, str] = Field(default_factory=dict)


class DataGovernanceRegistry:
    """In-memory registry for tracking and evaluating data governance policies."""

    def __init__(self) -> None:
        self._assets: Dict[str, DataAssetGovernance] = {}

    def register_asset(self, asset: DataAssetGovernance) -> DataAssetGovernance:
        """Register or update governance metadata for an asset."""
        self._assets[asset.asset_id] = asset
        return asset

    def get_asset(self, asset_id: str) -> Optional[DataAssetGovernance]:
        """Retrieve governance metadata for an asset, or None if not found."""
        return self._assets.get(asset_id)

    def check_access(self, asset_id: str, role: str, action: str) -> bool:
        """Return True if the role is permitted to perform the action on the asset."""
        asset = self._assets.get(asset_id)
        if asset is None:
            return False
        perm = asset.source_permission
        return role in perm.allowed_roles and action in perm.allowed_actions

    def is_expired(self, asset_id: str, age_days: int) -> bool:
        """Return True if the asset has exceeded its retention period."""
        asset = self._assets.get(asset_id)
        if asset is None:
            return False
        return age_days >= asset.retention_policy.retention_days

    def can_delete(self, asset_id: str, has_approval: bool = False) -> bool:
        """Return True if the asset can be deleted given current approval status."""
        asset = self._assets.get(asset_id)
        if asset is None:
            return False
        req = asset.deletion_requirement
        if not req.deletable:
            return False
        if req.requires_approval and not has_approval:
            return False
        return True

    def list_by_classification(
        self, classification: DataClassification
    ) -> List[DataAssetGovernance]:
        """List all registered assets matching the given classification."""
        return [
            asset
            for asset in self._assets.values()
            if asset.classification == classification
        ]
