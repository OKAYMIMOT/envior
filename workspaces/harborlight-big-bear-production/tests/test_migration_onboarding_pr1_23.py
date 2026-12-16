"""Unit, API, and UI tests for PR 1.23 — 9.5 Migration and onboarding."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.migration_onboarding import (
    MigrationOnboardingService,
    migration_onboarding_service,
)


@pytest.fixture(autouse=True)
def reset_singleton_service() -> None:
    migration_onboarding_service.mappings.clear()
    migration_onboarding_service.batches.clear()
    migration_onboarding_service.imported_records.clear()
    migration_onboarding_service.accounts.clear()
    migration_onboarding_service.handover_items.clear()
    migration_onboarding_service.audit_log.clear()
    migration_onboarding_service._seed_defaults()


def test_mapping_blocks_prohibited_excess_pii_when_mapped() -> None:
    svc = MigrationOnboardingService()
    with pytest.raises(ValueError, match="Prohibited excess PII"):
        svc.create_mapping(
            name="Legacy Intake Sheet",
            source_system="excel",
            created_by="director-1",
            entries=[
                {"source_column": "Full Name", "target_field": "household_name", "required": True},
                {"source_column": "SSN", "target_field": "ssn", "action": "map"},
            ],
        )


def test_stage_clean_dedup_validate_sample_approve_commit_rollback_export() -> None:
    svc = MigrationOnboardingService()
    spec = svc.create_mapping(
        name="Big Bear 2025 Sheet",
        source_system="google_sheets",
        created_by="director-1",
        entries=[
            {"source_column": "Full Name", "target_field": "household_name", "required": True},
            {"source_column": "Phone", "target_field": "contact_phone"},
            {"source_column": "Size", "target_field": "household_size"},
            {"source_column": "SSN", "action": "drop"},
        ],
    )

    raw_rows = [
        {"Full Name": "  Jane Doe ", "Phone": "909-555-1234", "Size": "3", "SSN": "123-45-6789", "ExtraNote": "dropme"},
        {"Full Name": "Jane Doe", "Phone": "(909) 555-1234", "Size": "3", "SSN": "123-45-6789"},
        {"Full Name": "", "Phone": "909-555-0000", "Size": "bad"},
        {"Full Name": "Carlos Ruiz", "Phone": "19095559876", "Size": "4"},
    ]

    batch = svc.stage_batch(
        mapping_id=spec.mapping_id,
        source_name="2025-households.csv",
        uploaded_by="staff-1",
        records=raw_rows,
    )
    summary = batch.summary()
    assert summary["total_rows"] == 4
    assert summary["valid_rows"] == 2
    assert summary["duplicate_rows"] == 1
    assert summary["invalid_rows"] == 1
    assert len(batch.source_checksum) == 64

    # Original records preserved immutably
    assert batch.original_records[0]["SSN"] == "123-45-6789"
    # Cleaned record dropped SSN and unmapped ExtraNote, normalized phone
    assert "ssn" not in batch.cleaned_records[0].cleaned_data
    assert batch.cleaned_records[0].cleaned_data["contact_phone"] == "(909) 555-1234"
    assert batch.cleaned_records[0].cleaned_data["household_size"] == 3
    assert "SSN" in batch.cleaned_records[0].dropped_fields
    assert "ExtraNote" in batch.cleaned_records[0].dropped_fields

    # Cannot approve before sample test-import
    with pytest.raises(ValueError, match="sample test-import"):
        svc.approve_batch(batch.batch_id, approved_by="director-1")

    # Cannot commit before approval
    with pytest.raises(ValueError, match="explicitly approved"):
        svc.commit_batch(batch.batch_id, committed_by="staff-1")

    # Run sample test-import
    sample = svc.run_sample_import(batch.batch_id, sample_size=2, actor="staff-1")
    assert sample["dry_run"] is True
    assert sample["sample_size"] == 2
    assert "SSN" in sample["dropped_pii_or_unmapped_fields"]

    # Approve and commit
    svc.approve_batch(batch.batch_id, approved_by="director-1", approval_notes="Verified minimal fields")
    committed = svc.commit_batch(batch.batch_id, committed_by="staff-1")
    assert committed.status == "committed"
    assert len(committed.imported_record_ids) == 2
    assert len(svc.imported_records) == 2

    # Export bundle preserves original records and rollback metadata
    bundle = svc.export_batch_bundle(batch.batch_id)
    assert len(bundle["original_records_preserved"]) == 4
    assert bundle["rollback_plan"]["can_rollback"] is True

    # Rollback removes imported records while preserving originals
    rolled = svc.rollback_batch(batch.batch_id, rolled_back_by="director-1", reason="Duplicate source file")
    assert rolled.status == "rolled_back"
    assert len(svc.imported_records) == 0
    assert len(rolled.original_records) == 4


def test_accounts_training_offboarding_and_handover() -> None:
    svc = MigrationOnboardingService()
    acct = svc.create_account(
        display_name="Maria Lopez",
        email="maria@bigbearpantry.org",
        role="intake_coordinator",
        created_by="director-1",
        mfa_enrolled=True,
    )
    assert acct.status == "onboarding"

    active = svc.complete_training(
        acct.user_id,
        modules=["privacy-basics", "intake-workflow"],
        verified_by="director-1",
    )
    assert active.status == "active"
    assert active.training_completed is True

    offboarded = svc.offboard_account(
        acct.user_id,
        offboarded_by="director-1",
        reason="Seasonal volunteer concluded",
    )
    assert offboarded.status == "offboarded"
    assert offboarded.sessions_revoked is True

    # Complete all handover items
    for item_id in list(svc.handover_items.keys()):
        svc.complete_handover_item(item_id, completed_by="director-1", evidence_note="Signed off")
    summary = svc.get_summary()
    assert summary["handover_ready"] is True


def test_api_and_ui_endpoints() -> None:
    client = TestClient(create_app())

    # Create mapping via API
    r_map = client.post(
        "/api/v1/migration-onboarding/mappings",
        json={
            "name": "API Intake Mapping",
            "source_system": "csv",
            "created_by": "director-1",
            "entries": [
                {"source_column": "Name", "target_field": "household_name", "required": True},
                {"source_column": "Phone", "target_field": "contact_phone"},
                {"source_column": "SSN", "action": "drop"},
            ],
        },
    )
    assert r_map.status_code == 201
    mapping_id = r_map.json()["mapping_id"]

    # Stage batch via API
    r_batch = client.post(
        "/api/v1/migration-onboarding/batches",
        json={
            "mapping_id": mapping_id,
            "source_name": "pilot.csv",
            "uploaded_by": "staff-1",
            "records": [
                {"Name": "Alex Rivera", "Phone": "9095551111", "SSN": "000-00-0000"},
            ],
        },
    )
    assert r_batch.status_code == 201
    batch_id = r_batch.json()["batch_id"]

    # Sample import, approve, commit, export, rollback
    assert client.post(f"/api/v1/migration-onboarding/batches/{batch_id}/sample-import", json={"sample_size": 1}).status_code == 200
    assert client.post(f"/api/v1/migration-onboarding/batches/{batch_id}/approve", json={"approved_by": "director-1"}).status_code == 200
    assert client.post(f"/api/v1/migration-onboarding/batches/{batch_id}/commit", json={"committed_by": "staff-1"}).status_code == 200
    assert client.get(f"/api/v1/migration-onboarding/batches/{batch_id}/export").status_code == 200
    assert client.post(
        f"/api/v1/migration-onboarding/batches/{batch_id}/rollback",
        json={"rolled_back_by": "director-1", "reason": "Test rollback"},
    ).status_code == 200

    # Account & handover via API
    r_acct = client.post(
        "/api/v1/migration-onboarding/accounts",
        json={"display_name": "Samira Patel", "email": "samira@bigbearpantry.org", "role": "staff"},
    )
    assert r_acct.status_code == 201
    user_id = r_acct.json()["user_id"]
    assert client.post(
        f"/api/v1/migration-onboarding/accounts/{user_id}/training",
        json={"modules": ["pantry-ops"], "verified_by": "director-1", "mfa_enrolled": True},
    ).status_code == 200
    assert client.post(
        f"/api/v1/migration-onboarding/accounts/{user_id}/offboard",
        json={"offboarded_by": "director-1", "reason": "Role ended"},
    ).status_code == 200

    r_handover = client.post(
        "/api/v1/migration-onboarding/handover/ho-owner/complete",
        json={"completed_by": "director-1", "evidence_note": "Owner assigned"},
    )
    assert r_handover.status_code == 200

    # Summary & audit
    assert client.get("/api/v1/migration-onboarding/summary").status_code == 200
    assert len(client.get("/api/v1/migration-onboarding/audit").json()) >= 8

    # UI view
    r_ui = client.get("/ui/migration-onboarding")
    assert r_ui.status_code == 200
    assert "PR 1.23" in r_ui.text
    assert "Migration &amp; Onboarding" in r_ui.text
    assert "API Intake Mapping" in r_ui.text
    assert "Samira Patel" in r_ui.text
