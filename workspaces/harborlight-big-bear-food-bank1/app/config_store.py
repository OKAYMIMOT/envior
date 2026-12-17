"""Persistent JSON settings store and audit log for organization configuration."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.org_config import (
    ConfigAuditEntry,
    OrganizationConfig,
    ValidationResult,
    validate_organization_config,
)

CONFIG_SECTIONS = (
    "profile",
    "branding",
    "contact",
    "operating_hours",
    "distribution_locations",
    "distribution_schedules",
    "inventory_categories",
    "storage_locations",
    "language",
    "policies",
)


class OrganizationConfigStore:
    """File-backed organization configuration store with immutable audit logging."""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        base_dir = (
            Path(data_dir)
            if data_dir is not None
            else Path(__file__).resolve().parent.parent / "data"
        )
        self.data_dir = base_dir
        self.config_path = self.data_dir / "organization_config.json"
        self.audit_path = self.data_dir / "organization_audit.json"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._config: OrganizationConfig = self._load_config()
        self._audit_log: list[ConfigAuditEntry] = self._load_audit_log()

    def _load_config(self) -> OrganizationConfig:
        if self.config_path.exists():
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            return OrganizationConfig.model_validate(raw)
        default_cfg = OrganizationConfig()
        self._save_config(default_cfg)
        return default_cfg

    def _save_config(self, config: OrganizationConfig) -> None:
        self.config_path.write_text(
            json.dumps(config.model_dump(), indent=2),
            encoding="utf-8",
        )

    def _load_audit_log(self) -> list[ConfigAuditEntry]:
        if self.audit_path.exists():
            raw = json.loads(self.audit_path.read_text(encoding="utf-8"))
            return [ConfigAuditEntry.model_validate(item) for item in raw]
        return []

    def _save_audit_log(self) -> None:
        self.audit_path.write_text(
            json.dumps([entry.model_dump() for entry in self._audit_log], indent=2),
            encoding="utf-8",
        )

    def get_config(self) -> OrganizationConfig:
        return self._config.model_copy(deep=True)

    def get_audit_log(self, limit: int = 100) -> list[ConfigAuditEntry]:
        return list(reversed(self._audit_log[-limit:]))

    def update_config(
        self,
        new_config: OrganizationConfig,
        *,
        actor_id: str,
        actor_role: str,
        reason: str = "",
        action: str = "update_organization_config",
    ) -> tuple[OrganizationConfig, ValidationResult, ConfigAuditEntry | None]:
        validation = validate_organization_config(new_config)
        if not validation.valid:
            return self.get_config(), validation, None

        old_dump = self._config.model_dump()
        new_dump = new_config.model_dump()

        changed_sections: list[str] = []
        diff: dict[str, Any] = {}
        for section in CONFIG_SECTIONS:
            if old_dump.get(section) != new_dump.get(section):
                changed_sections.append(section)
                diff[section] = {
                    "previous": old_dump.get(section),
                    "new": new_dump.get(section),
                }

        prev_version = self._config.version
        now_iso = datetime.now(timezone.utc).isoformat()
        updated = new_config.model_copy(
            update={
                "version": prev_version + 1,
                "updated_at": now_iso,
                "updated_by": actor_id,
            }
        )

        audit_entry = ConfigAuditEntry(
            audit_id=f"aud-{uuid.uuid4().hex[:12]}",
            timestamp=now_iso,
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            changed_sections=changed_sections,
            previous_version=prev_version,
            new_version=updated.version,
            reason=reason,
            diff=diff,
        )

        self._config = updated
        self._audit_log.append(audit_entry)
        self._save_config(updated)
        self._save_audit_log()
        return updated.model_copy(deep=True), validation, audit_entry

    def patch_section(
        self,
        section: str,
        value: Any,
        *,
        actor_id: str,
        actor_role: str,
        reason: str = "",
    ) -> tuple[OrganizationConfig, ValidationResult, ConfigAuditEntry | None]:
        if section not in CONFIG_SECTIONS:
            raise ValueError(f"Unsupported configuration section: '{section}'")
        current_data = self._config.model_dump()
        current_data[section] = value
        candidate = OrganizationConfig.model_validate(current_data)
        return self.update_config(
            candidate,
            actor_id=actor_id,
            actor_role=actor_role,
            reason=reason,
            action=f"update_{section}",
        )
