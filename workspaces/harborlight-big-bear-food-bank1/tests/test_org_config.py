"""Unit and API tests for PR QA-24 — Big Bear Organization Configuration."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.org_routes import create_org_app as create_app
from app.org_config import (
    ContactInformation,
    DistributionLocation,
    DistributionSchedule,
    InventoryCategory,
    LanguageSettings,
    OperatingHoursEntry,
    OperationalPolicies,
    OrganizationBranding,
    OrganizationConfig,
    OrganizationProfile,
    StorageLocation,
    validate_organization_config,
)

ADMIN_HEADERS = {
    "X-Admin-Role": "org_admin",
    "X-Actor-Id": "admin@bigbearfoodbank.org",
}


def _sample_big_bear_config() -> OrganizationConfig:
    """Build a realistic Big Bear Food Bank configuration via data (not hardcoded logic)."""
    return OrganizationConfig(
        profile=OrganizationProfile(
            organization_id="big-bear-food-bank",
            name="Big Bear Food Bank",
            legal_name="Big Bear Community Food Bank Inc.",
            slug="big-bear-food-bank",
            description="Serving Big Bear Valley households with nutritious food.",
            time_zone="America/Los_Angeles",
        ),
        branding=OrganizationBranding(
            primary_color="#1B4965",
            secondary_color="#62B6CB",
            accent_color="#CA6702",
            logo_url="https://example.org/bigbear-logo.png",
            tagline="Neighbors Helping Neighbors in Big Bear Valley",
            banner_message="Winter distribution hours are active.",
        ),
        contact=ContactInformation(
            email="info@bigbearfoodbank.org",
            phone="909-555-0142",
            website="https://bigbearfoodbank.org",
            street_address="40123 Big Bear Blvd",
            city="Big Bear Lake",
            state="CA",
            postal_code="92315",
            emergency_contact="909-555-0199",
        ),
        operating_hours=[
            OperatingHoursEntry(
                day_of_week="tuesday",
                open_time="09:00",
                close_time="15:00",
                is_closed=False,
            ),
            OperatingHoursEntry(
                day_of_week="thursday",
                open_time="10:00",
                close_time="16:00",
                is_closed=False,
            ),
            OperatingHoursEntry(
                day_of_week="sunday",
                is_closed=True,
                notes="Closed Sundays",
            ),
        ],
        distribution_locations=[
            DistributionLocation(
                id="loc-main",
                name="Main Pantry Hub",
                address="40123 Big Bear Blvd, Big Bear Lake, CA",
                capacity=150,
                accessibility_notes="ADA ramp and curbside pickup available",
            )
        ],
        distribution_schedules=[
            DistributionSchedule(
                id="sched-tue",
                location_id="loc-main",
                day_of_week="tuesday",
                start_time="09:30",
                end_time="13:30",
                frequency="weekly",
                max_households=120,
                walk_in_enabled=True,
            )
        ],
        inventory_categories=[
            InventoryCategory(
                id="cat-produce",
                name="Fresh Produce",
                code="PROD",
                temperature_zone="refrigerated",
                requires_expiration=True,
            ),
            InventoryCategory(
                id="cat-dry",
                name="Dry Pantry Staples",
                code="DRY",
                temperature_zone="ambient",
                requires_expiration=True,
            ),
        ],
        storage_locations=[
            StorageLocation(
                id="stor-cooler-1",
                name="Walk-In Cooler 1",
                code="COOL-1",
                temperature_zone="refrigerated",
                capacity_units=800,
            ),
            StorageLocation(
                id="stor-dry-1",
                name="Dry Rack A",
                code="DRY-A",
                temperature_zone="ambient",
                capacity_units=1500,
            ),
        ],
        language=LanguageSettings(
            default_language="en",
            supported_languages=["en", "es"],
            bilingual_notices_enabled=True,
        ),
        policies=OperationalPolicies(
            walk_in_allowed=True,
            appointment_required=False,
            id_required=False,
            household_visit_limit_per_month=4,
            proxy_pickup_allowed=True,
            data_retention_days=365,
            custom_policies={"winter_storm_flex_pickup": True},
        ),
    )


def test_default_config_is_generic_and_valid(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)

    res = client.get("/api/v1/organization/config")
    assert res.status_code == 200
    data = res.json()
    assert data["profile"]["slug"] != "big-bear-food-bank"
    assert data["profile"]["time_zone"] == "UTC"
    assert data["version"] == 1


def test_authorized_admin_can_configure_big_bear_and_audit_is_recorded(
    tmp_path: Path,
) -> None:
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)
    cfg = _sample_big_bear_config()

    res = client.put(
        "/api/v1/organization/config",
        headers=ADMIN_HEADERS,
        json={
            "config": cfg.model_dump(),
            "reason": "Initial Big Bear Food Bank onboarding",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["validation"]["valid"] is True
    assert body["config"]["version"] == 2
    assert body["config"]["profile"]["name"] == "Big Bear Food Bank"
    assert body["config"]["profile"]["time_zone"] == "America/Los_Angeles"
    assert body["audit_entry"]["actor_id"] == "admin@bigbearfoodbank.org"
    assert "profile" in body["audit_entry"]["changed_sections"]
    assert "distribution_locations" in body["audit_entry"]["changed_sections"]

    # Verify persistence across app restarts
    reloaded_app = create_app(data_dir=tmp_path)
    reloaded_client = TestClient(reloaded_app)
    get_res = reloaded_client.get("/api/v1/organization/config")
    assert get_res.status_code == 200
    assert get_res.json()["profile"]["name"] == "Big Bear Food Bank"
    assert get_res.json()["version"] == 2

    # Verify audit log retrieval
    audit_res = reloaded_client.get("/api/v1/organization/audit", headers=ADMIN_HEADERS)
    assert audit_res.status_code == 200
    entries = audit_res.json()
    assert len(entries) == 1
    assert entries[0]["reason"] == "Initial Big Bear Food Bank onboarding"


def test_unauthorized_caller_cannot_modify_or_read_audit(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)

    res_no_headers = client.patch(
        "/api/v1/organization/config/branding",
        json={"value": {"primary_color": "#000000"}, "reason": "Unauthorized"},
    )
    assert res_no_headers.status_code == 403

    res_non_admin = client.patch(
        "/api/v1/organization/config/branding",
        headers={"X-Admin-Role": "volunteer", "X-Actor-Id": "vol-1"},
        json={"value": {"primary_color": "#000000"}, "reason": "Volunteer attempt"},
    )
    assert res_non_admin.status_code == 403

    res_audit = client.get("/api/v1/organization/audit")
    assert res_audit.status_code == 403


def test_patch_section_updates_single_section_and_audits(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)

    res = client.patch(
        "/api/v1/organization/config/language",
        headers=ADMIN_HEADERS,
        json={
            "value": {
                "default_language": "en",
                "supported_languages": ["en", "es"],
                "bilingual_notices_enabled": True,
            },
            "reason": "Enable Spanish notices",
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["config"]["language"]["bilingual_notices_enabled"] is True
    assert body["audit_entry"]["action"] == "update_language"
    assert body["audit_entry"]["changed_sections"] == ["language"]


def test_validation_catches_invalid_timezone_colors_hours_and_references(
    tmp_path: Path,
) -> None:
    bad_cfg = _sample_big_bear_config()
    bad_cfg.profile.time_zone = "Mars/Olympus_Mons"
    bad_cfg.branding.primary_color = "not-a-hex"
    bad_cfg.operating_hours = [
        OperatingHoursEntry(
            day_of_week="monday",
            open_time="17:00",
            close_time="09:00",
            is_closed=False,
        )
    ]
    bad_cfg.distribution_schedules = [
        DistributionSchedule(
            id="sched-bad",
            location_id="nonexistent-loc",
            day_of_week="monday",
            start_time="14:00",
            end_time="12:00",
        )
    ]
    bad_cfg.language = LanguageSettings(
        default_language="fr",
        supported_languages=["en", "es"],
    )

    result = validate_organization_config(bad_cfg)
    assert result.valid is False
    fields = {issue.field for issue in result.issues}
    assert "profile.time_zone" in fields
    assert "branding.primary_color" in fields
    assert "operating_hours[0]" in fields
    assert "distribution_schedules[0].location_id" in fields
    assert "language.default_language" in fields

    # API /validate and PUT should reject invalid config
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)
    val_res = client.post("/api/v1/organization/validate", json=bad_cfg.model_dump())
    assert val_res.status_code == 200
    assert val_res.json()["valid"] is False

    put_res = client.put(
        "/api/v1/organization/config",
        headers=ADMIN_HEADERS,
        json={"config": bad_cfg.model_dump(), "reason": "Bad config"},
    )
    assert put_res.status_code == 422


def test_health_and_ui_routes_mounted(tmp_path: Path) -> None:
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    ui_res = client.get("/api/v1/organization/ui")
    assert ui_res.status_code == 200
    assert "Organization Configuration" in ui_res.text
    assert "/api/v1/organization/config" in ui_res.text
