"""PR 1.23 — 9.5 Migration and onboarding domain service.

Implements:
- Source spreadsheet/form to canonical target field mapping with PII minimization
- Cleaning, deduplication, validation, and non-destructive sample test-import
- Explicit human approval gate for fields and records to import
- Original record preservation, rollback, and export bundle generation
- Staff user accounts, role assignments, onboarding/offboarding, training, and admin handover
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


PROHIBITED_PII_FIELDS: frozenset[str] = frozenset(
    {
        "ssn",
        "social_security_number",
        "drivers_license",
        "driver_license",
        "immigration_status",
        "citizenship_status",
        "bank_account",
        "routing_number",
        "credit_card",
        "passport_number",
    }
)

ALLOWED_ROLES: frozenset[str] = frozenset(
    {
        "director",
        "staff",
        "intake_coordinator",
        "inventory_manager",
        "volunteer_lead",
        "read_only_auditor",
    }
)

REQUIRED_TARGET_FIELDS: frozenset[str] = frozenset({"household_name"})


def _normalize_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


def _normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D+", "", raw)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return raw.strip()


@dataclass
class FieldMappingEntry:
    source_column: str
    target_field: str | None
    action: str = "map"  # map | redact | drop
    pii_classification: str = "required_minimal"  # required_minimal | optional_minimized | prohibited_excess_pii
    required: bool = False
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_column": self.source_column,
            "target_field": self.target_field,
            "action": self.action,
            "pii_classification": self.pii_classification,
            "required": self.required,
            "notes": self.notes,
        }


@dataclass
class FieldMappingSpec:
    mapping_id: str
    name: str
    source_system: str
    created_by: str
    created_at: str
    entries: list[FieldMappingEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mapping_id": self.mapping_id,
            "name": self.name,
            "source_system": self.source_system,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "entries": [e.to_dict() for e in self.entries],
        }


@dataclass
class CleanedRecord:
    row_index: int
    cleaned_data: dict[str, Any]
    dedup_key: str
    status: str  # valid | duplicate | invalid
    duplicate_of_row: int | None = None
    validation_errors: list[str] = field(default_factory=list)
    dropped_fields: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_index": self.row_index,
            "cleaned_data": dict(self.cleaned_data),
            "dedup_key": self.dedup_key,
            "status": self.status,
            "duplicate_of_row": self.duplicate_of_row,
            "validation_errors": list(self.validation_errors),
            "dropped_fields": list(self.dropped_fields),
        }


@dataclass
class MigrationBatch:
    batch_id: str
    mapping_id: str
    source_name: str
    uploaded_by: str
    created_at: str
    original_records: list[dict[str, Any]]
    source_checksum: str
    cleaned_records: list[CleanedRecord]
    status: str = "staged"  # staged | sample_tested | approved | committed | rolled_back
    sample_test_result: dict[str, Any] | None = None
    approved_by: str | None = None
    approved_at: str | None = None
    approval_notes: str = ""
    approved_fields: list[str] = field(default_factory=list)
    committed_by: str | None = None
    committed_at: str | None = None
    imported_record_ids: list[str] = field(default_factory=list)
    rolled_back_by: str | None = None
    rolled_back_at: str | None = None
    rollback_reason: str = ""

    def summary(self) -> dict[str, Any]:
        valid_count = sum(1 for r in self.cleaned_records if r.status == "valid")
        dup_count = sum(1 for r in self.cleaned_records if r.status == "duplicate")
        invalid_count = sum(1 for r in self.cleaned_records if r.status == "invalid")
        return {
            "batch_id": self.batch_id,
            "mapping_id": self.mapping_id,
            "source_name": self.source_name,
            "uploaded_by": self.uploaded_by,
            "created_at": self.created_at,
            "source_checksum": self.source_checksum,
            "status": self.status,
            "total_rows": len(self.original_records),
            "valid_rows": valid_count,
            "duplicate_rows": dup_count,
            "invalid_rows": invalid_count,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at,
            "committed_by": self.committed_by,
            "committed_at": self.committed_at,
            "imported_count": len(self.imported_record_ids),
            "rolled_back_by": self.rolled_back_by,
            "rolled_back_at": self.rolled_back_at,
        }


@dataclass
class StaffAccount:
    user_id: str
    display_name: str
    email: str
    role: str
    status: str = "onboarding"  # onboarding | active | offboarded
    mfa_enrolled: bool = False
    training_completed: bool = False
    training_modules: list[str] = field(default_factory=list)
    created_by: str = "system"
    created_at: str = field(default_factory=_utc_now)
    offboarded_by: str | None = None
    offboarded_at: str | None = None
    offboarding_reason: str = ""
    sessions_revoked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "display_name": self.display_name,
            "email": self.email,
            "role": self.role,
            "status": self.status,
            "mfa_enrolled": self.mfa_enrolled,
            "training_completed": self.training_completed,
            "training_modules": list(self.training_modules),
            "created_by": self.created_by,
            "created_at": self.created_at,
            "offboarded_by": self.offboarded_by,
            "offboarded_at": self.offboarded_at,
            "offboarding_reason": self.offboarding_reason,
            "sessions_revoked": self.sessions_revoked,
        }


@dataclass
class HandoverItem:
    item_id: str
    title: str
    category: str
    completed: bool = False
    completed_by: str | None = None
    completed_at: str | None = None
    evidence_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "title": self.title,
            "category": self.category,
            "completed": self.completed,
            "completed_by": self.completed_by,
            "completed_at": self.completed_at,
            "evidence_note": self.evidence_note,
        }


class MigrationOnboardingService:
    """In-memory, audit-logged service for PR 1.23 (9.5 Migration and onboarding)."""

    def __init__(self) -> None:
        self.mappings: dict[str, FieldMappingSpec] = {}
        self.batches: dict[str, MigrationBatch] = {}
        self.imported_records: dict[str, dict[str, Any]] = {}
        self.accounts: dict[str, StaffAccount] = {}
        self.handover_items: dict[str, HandoverItem] = {}
        self.audit_log: list[dict[str, Any]] = []
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        default_items = [
            HandoverItem(
                item_id="ho-owner",
                title="Assign primary Big Bear operational admin owner",
                category="governance",
            ),
            HandoverItem(
                item_id="ho-mfa",
                title="Verify MFA enrollment for all privileged admin accounts",
                category="security",
            ),
            HandoverItem(
                item_id="ho-runbook",
                title="Review operator runbook and incident escalation contacts",
                category="operations",
            ),
            HandoverItem(
                item_id="ho-rollback",
                title="Verify original-record preservation and rollback export plan",
                category="migration",
            ),
            HandoverItem(
                item_id="ho-training",
                title="Confirm staff role training and offboarding procedure sign-off",
                category="onboarding",
            ),
        ]
        for item in default_items:
            self.handover_items[item.item_id] = item

    def _record_audit(self, action: str, actor: str, details: dict[str, Any]) -> None:
        self.audit_log.append(
            {
                "event_id": f"mig-evt-{uuid4().hex[:10]}",
                "timestamp": _utc_now(),
                "action": action,
                "actor": actor,
                "details": details,
            }
        )

    # ------------------------------------------------------------------
    # 1. Field Mapping & PII Minimization
    # ------------------------------------------------------------------
    def create_mapping(
        self,
        *,
        name: str,
        source_system: str,
        created_by: str,
        entries: list[dict[str, Any]],
    ) -> FieldMappingSpec:
        if not name.strip():
            raise ValueError("Mapping name is required.")
        if not entries:
            raise ValueError("At least one field mapping entry is required.")

        parsed_entries: list[FieldMappingEntry] = []
        for raw in entries:
            source_col = str(raw.get("source_column", "")).strip()
            if not source_col:
                raise ValueError("Every mapping entry must specify source_column.")
            action = str(raw.get("action", "map")).strip().lower()
            if action not in {"map", "redact", "drop"}:
                raise ValueError(f"Unsupported mapping action: {action}")

            target_field = raw.get("target_field")
            target_norm = _normalize_key(str(target_field)) if target_field else None
            source_norm = _normalize_key(source_col)

            is_prohibited = (
                source_norm in PROHIBITED_PII_FIELDS
                or (target_norm is not None and target_norm in PROHIBITED_PII_FIELDS)
            )
            if is_prohibited and action == "map":
                raise ValueError(
                    f"Prohibited excess PII column '{source_col}' cannot be mapped; "
                    "set action to 'drop' or 'redact'."
                )

            pii_class = str(
                raw.get(
                    "pii_classification",
                    "prohibited_excess_pii" if is_prohibited else "required_minimal",
                )
            )
            if action == "map" and not target_norm:
                raise ValueError(f"Mapped column '{source_col}' requires a target_field.")

            parsed_entries.append(
                FieldMappingEntry(
                    source_column=source_col,
                    target_field=target_norm if action == "map" else None,
                    action=action,
                    pii_classification=pii_class,
                    required=bool(raw.get("required", False)),
                    notes=str(raw.get("notes", "")).strip(),
                )
            )

        spec = FieldMappingSpec(
            mapping_id=f"map-{uuid4().hex[:8]}",
            name=name.strip(),
            source_system=source_system.strip() or "spreadsheet",
            created_by=created_by.strip() or "staff",
            created_at=_utc_now(),
            entries=parsed_entries,
        )
        self.mappings[spec.mapping_id] = spec
        self._record_audit(
            "mapping_created",
            spec.created_by,
            {"mapping_id": spec.mapping_id, "name": spec.name, "entry_count": len(parsed_entries)},
        )
        return spec

    # ------------------------------------------------------------------
    # 2. Stage, Clean, Deduplicate, Validate & Sample Test-Import
    # ------------------------------------------------------------------
    def stage_batch(
        self,
        *,
        mapping_id: str,
        source_name: str,
        uploaded_by: str,
        records: list[dict[str, Any]],
    ) -> MigrationBatch:
        spec = self.mappings.get(mapping_id)
        if spec is None:
            raise KeyError(f"Mapping '{mapping_id}' not found.")
        if not records:
            raise ValueError("Source records list cannot be empty.")

        # Preserve immutable copy and checksum of original records
        originals = [dict(r) for r in records]
        canonical_json = json.dumps(originals, sort_keys=True, default=str).encode("utf-8")
        checksum = hashlib.sha256(canonical_json).hexdigest()

        entry_by_source = {e.source_column: e for e in spec.entries}
        seen_dedup_keys: dict[str, int] = {}
        cleaned_records: list[CleanedRecord] = []

        for idx, raw_row in enumerate(originals):
            cleaned: dict[str, Any] = {}
            errors: list[str] = []
            dropped: list[str] = []

            for col, val in raw_row.items():
                entry = entry_by_source.get(col)
                if entry is None:
                    # Unmapped columns are dropped by default to minimize historical PII
                    dropped.append(col)
                    continue
                if entry.action in {"drop", "redact"}:
                    dropped.append(col)
                    continue
                assert entry.target_field is not None
                str_val = "" if val is None else str(val).strip()
                if entry.target_field == "contact_phone" and str_val:
                    cleaned[entry.target_field] = _normalize_phone(str_val)
                elif entry.target_field == "household_size" and str_val:
                    try:
                        size = int(str_val)
                        if size < 1:
                            errors.append("household_size must be >= 1")
                        else:
                            cleaned[entry.target_field] = size
                    except ValueError:
                        errors.append(f"household_size '{str_val}' is not a valid integer")
                else:
                    cleaned[entry.target_field] = str_val

            for entry in spec.entries:
                if entry.action == "map" and entry.required and entry.target_field:
                    val = cleaned.get(entry.target_field)
                    if val is None or (isinstance(val, str) and not val.strip()):
                        errors.append(f"Missing required field '{entry.target_field}'")

            for req_field in REQUIRED_TARGET_FIELDS:
                if req_field not in cleaned or not str(cleaned[req_field]).strip():
                    msg = f"Missing required field '{req_field}'"
                    if msg not in errors:
                        errors.append(msg)

            name_key = _normalize_key(str(cleaned.get("household_name", "")))
            phone_key = re.sub(r"\D+", "", str(cleaned.get("contact_phone", "")))
            dedup_key = f"{name_key}|{phone_key}"

            dup_of: int | None = None
            if errors:
                status = "invalid"
            elif dedup_key in seen_dedup_keys and name_key:
                status = "duplicate"
                dup_of = seen_dedup_keys[dedup_key]
            else:
                status = "valid"
                if name_key:
                    seen_dedup_keys[dedup_key] = idx

            cleaned_records.append(
                CleanedRecord(
                    row_index=idx,
                    cleaned_data=cleaned,
                    dedup_key=dedup_key,
                    status=status,
                    duplicate_of_row=dup_of,
                    validation_errors=errors,
                    dropped_fields=sorted(set(dropped)),
                )
            )

        batch = MigrationBatch(
            batch_id=f"mig-{uuid4().hex[:8]}",
            mapping_id=mapping_id,
            source_name=source_name.strip() or "legacy-import",
            uploaded_by=uploaded_by.strip() or "staff",
            created_at=_utc_now(),
            original_records=originals,
            source_checksum=checksum,
            cleaned_records=cleaned_records,
        )
        self.batches[batch.batch_id] = batch
        self._record_audit(
            "batch_staged",
            batch.uploaded_by,
            {
                "batch_id": batch.batch_id,
                "mapping_id": mapping_id,
                "total_rows": len(originals),
                "source_checksum": checksum,
            },
        )
        return batch

    def run_sample_import(
        self, batch_id: str, *, sample_size: int = 5, actor: str = "staff"
    ) -> dict[str, Any]:
        batch = self.batches.get(batch_id)
        if batch is None:
            raise KeyError(f"Batch '{batch_id}' not found.")
        if sample_size < 1:
            raise ValueError("sample_size must be >= 1.")

        sample = batch.cleaned_records[:sample_size]
        dropped_union = sorted({f for r in batch.cleaned_records for f in r.dropped_fields})
        result = {
            "batch_id": batch.batch_id,
            "dry_run": True,
            "tested_at": _utc_now(),
            "tested_by": actor,
            "sample_size": len(sample),
            "total_rows": len(batch.cleaned_records),
            "valid_rows": sum(1 for r in batch.cleaned_records if r.status == "valid"),
            "duplicate_rows": sum(1 for r in batch.cleaned_records if r.status == "duplicate"),
            "invalid_rows": sum(1 for r in batch.cleaned_records if r.status == "invalid"),
            "dropped_pii_or_unmapped_fields": dropped_union,
            "sample_preview": [r.to_dict() for r in sample],
        }
        batch.sample_test_result = result
        if batch.status == "staged":
            batch.status = "sample_tested"
        self._record_audit(
            "sample_import_tested",
            actor,
            {"batch_id": batch.batch_id, "sample_size": len(sample)},
        )
        return result

    # ------------------------------------------------------------------
    # 3. Approval Gate, Commit, Rollback & Export
    # ------------------------------------------------------------------
    def approve_batch(
        self,
        batch_id: str,
        *,
        approved_by: str,
        approval_notes: str = "",
    ) -> MigrationBatch:
        batch = self.batches.get(batch_id)
        if batch is None:
            raise KeyError(f"Batch '{batch_id}' not found.")
        if not approved_by.strip():
            raise ValueError("approved_by is required for migration approval.")
        if batch.sample_test_result is None:
            raise ValueError("Run a sample test-import before approving this batch.")

        spec = self.mappings[batch.mapping_id]
        batch.approved_by = approved_by.strip()
        batch.approved_at = _utc_now()
        batch.approval_notes = approval_notes.strip()
        batch.approved_fields = [
            e.target_field for e in spec.entries if e.action == "map" and e.target_field
        ]
        batch.status = "approved"
        self._record_audit(
            "batch_approved",
            batch.approved_by,
            {
                "batch_id": batch.batch_id,
                "approved_fields": batch.approved_fields,
                "approval_notes": batch.approval_notes,
            },
        )
        return batch

    def commit_batch(self, batch_id: str, *, committed_by: str) -> MigrationBatch:
        batch = self.batches.get(batch_id)
        if batch is None:
            raise KeyError(f"Batch '{batch_id}' not found.")
        if batch.status != "approved" or not batch.approved_by:
            raise ValueError(
                "Batch must be explicitly approved after sample test-import before committing."
            )

        imported_ids: list[str] = []
        for rec in batch.cleaned_records:
            if rec.status != "valid":
                continue
            rec_id = f"imp-{batch.batch_id}-{rec.row_index}"
            self.imported_records[rec_id] = {
                "record_id": rec_id,
                "batch_id": batch.batch_id,
                "row_index": rec.row_index,
                "data": dict(rec.cleaned_data),
                "imported_at": _utc_now(),
            }
            imported_ids.append(rec_id)

        batch.imported_record_ids = imported_ids
        batch.committed_by = committed_by.strip() or "staff"
        batch.committed_at = _utc_now()
        batch.status = "committed"
        self._record_audit(
            "batch_committed",
            batch.committed_by,
            {"batch_id": batch.batch_id, "imported_count": len(imported_ids)},
        )
        return batch

    def rollback_batch(
        self, batch_id: str, *, rolled_back_by: str, reason: str
    ) -> MigrationBatch:
        batch = self.batches.get(batch_id)
        if batch is None:
            raise KeyError(f"Batch '{batch_id}' not found.")
        if batch.status != "committed":
            raise ValueError("Only committed batches can be rolled back.")
        if not reason.strip():
            raise ValueError("A rollback reason is required.")

        for rec_id in batch.imported_record_ids:
            self.imported_records.pop(rec_id, None)

        batch.rolled_back_by = rolled_back_by.strip() or "staff"
        batch.rolled_back_at = _utc_now()
        batch.rollback_reason = reason.strip()
        batch.status = "rolled_back"
        self._record_audit(
            "batch_rolled_back",
            batch.rolled_back_by,
            {
                "batch_id": batch.batch_id,
                "removed_count": len(batch.imported_record_ids),
                "reason": batch.rollback_reason,
            },
        )
        return batch

    def export_batch_bundle(self, batch_id: str) -> dict[str, Any]:
        batch = self.batches.get(batch_id)
        if batch is None:
            raise KeyError(f"Batch '{batch_id}' not found.")
        spec = self.mappings[batch.mapping_id]
        return {
            "exported_at": _utc_now(),
            "batch_summary": batch.summary(),
            "mapping": spec.to_dict(),
            "original_records_preserved": [dict(r) for r in batch.original_records],
            "cleaned_records": [r.to_dict() for r in batch.cleaned_records],
            "rollback_plan": {
                "source_checksum": batch.source_checksum,
                "imported_record_ids": list(batch.imported_record_ids),
                "can_rollback": batch.status == "committed",
            },
        }

    # ------------------------------------------------------------------
    # 4. Staff Accounts, Roles, Training, Offboarding & Admin Handover
    # ------------------------------------------------------------------
    def create_account(
        self,
        *,
        display_name: str,
        email: str,
        role: str,
        created_by: str,
        mfa_enrolled: bool = False,
    ) -> StaffAccount:
        if not display_name.strip() or not email.strip():
            raise ValueError("display_name and email are required.")
        role_norm = role.strip().lower()
        if role_norm not in ALLOWED_ROLES:
            raise ValueError(f"Unsupported role '{role}'. Allowed: {sorted(ALLOWED_ROLES)}")

        account = StaffAccount(
            user_id=f"usr-{uuid4().hex[:8]}",
            display_name=display_name.strip(),
            email=email.strip().lower(),
            role=role_norm,
            status="onboarding",
            mfa_enrolled=mfa_enrolled,
            created_by=created_by.strip() or "admin",
        )
        self.accounts[account.user_id] = account
        self._record_audit(
            "account_created",
            account.created_by,
            {"user_id": account.user_id, "role": account.role},
        )
        return account

    def complete_training(
        self,
        user_id: str,
        *,
        modules: list[str],
        verified_by: str,
        mfa_enrolled: bool | None = None,
    ) -> StaffAccount:
        account = self.accounts.get(user_id)
        if account is None:
            raise KeyError(f"Account '{user_id}' not found.")
        if account.status == "offboarded":
            raise ValueError("Cannot complete training for an offboarded account.")
        if not modules:
            raise ValueError("At least one completed training module is required.")

        account.training_modules = sorted(set(account.training_modules + [m.strip() for m in modules if m.strip()]))
        account.training_completed = True
        if mfa_enrolled is not None:
            account.mfa_enrolled = mfa_enrolled
        account.status = "active"
        self._record_audit(
            "training_completed",
            verified_by.strip() or "admin",
            {"user_id": user_id, "modules": account.training_modules, "status": account.status},
        )
        return account

    def offboard_account(
        self,
        user_id: str,
        *,
        offboarded_by: str,
        reason: str,
    ) -> StaffAccount:
        account = self.accounts.get(user_id)
        if account is None:
            raise KeyError(f"Account '{user_id}' not found.")
        if not reason.strip():
            raise ValueError("Offboarding reason is required.")

        account.status = "offboarded"
        account.offboarded_by = offboarded_by.strip() or "admin"
        account.offboarded_at = _utc_now()
        account.offboarding_reason = reason.strip()
        account.sessions_revoked = True
        self._record_audit(
            "account_offboarded",
            account.offboarded_by,
            {"user_id": user_id, "reason": account.offboarding_reason, "sessions_revoked": True},
        )
        return account

    def complete_handover_item(
        self,
        item_id: str,
        *,
        completed_by: str,
        evidence_note: str = "",
    ) -> HandoverItem:
        item = self.handover_items.get(item_id)
        if item is None:
            raise KeyError(f"Handover item '{item_id}' not found.")
        if not completed_by.strip():
            raise ValueError("completed_by is required.")

        item.completed = True
        item.completed_by = completed_by.strip()
        item.completed_at = _utc_now()
        item.evidence_note = evidence_note.strip()
        self._record_audit(
            "handover_item_completed",
            item.completed_by,
            {"item_id": item_id, "title": item.title},
        )
        return item

    def get_summary(self) -> dict[str, Any]:
        handover_total = len(self.handover_items)
        handover_done = sum(1 for h in self.handover_items.values() if h.completed)
        return {
            "mappings_count": len(self.mappings),
            "batches_count": len(self.batches),
            "committed_batches": sum(1 for b in self.batches.values() if b.status == "committed"),
            "rolled_back_batches": sum(1 for b in self.batches.values() if b.status == "rolled_back"),
            "imported_records_active": len(self.imported_records),
            "accounts_total": len(self.accounts),
            "accounts_active": sum(1 for a in self.accounts.values() if a.status == "active"),
            "accounts_offboarded": sum(1 for a in self.accounts.values() if a.status == "offboarded"),
            "handover_completed": handover_done,
            "handover_total": handover_total,
            "handover_ready": handover_done == handover_total and handover_total > 0,
        }


migration_onboarding_service = MigrationOnboardingService()
