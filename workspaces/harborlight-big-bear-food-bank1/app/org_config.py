"""Organization configuration domain models and validation system.

Designed to be organization-agnostic: no food-bank-specific rules are hardcoded
into general application logic. Any organization (such as Big Bear Food Bank)
can be configured dynamically by an authorized administrator via API or UI.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
TIME_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DAYS_OF_WEEK = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)


class OrganizationProfile(BaseModel):
    organization_id: str = Field(default="default-org", min_length=1)
    name: str = Field(default="Harborlight Community Food Bank", min_length=1)
    legal_name: str = Field(default="")
    slug: str = Field(default="harborlight", min_length=1)
    description: str = Field(default="")
    time_zone: str = Field(default="UTC")


class OrganizationBranding(BaseModel):
    primary_color: str = Field(default="#1B4965")
    secondary_color: str = Field(default="#62B6CB")
    accent_color: str = Field(default="#CA6702")
    logo_url: str = Field(default="")
    tagline: str = Field(default="")
    banner_message: str = Field(default="")


class ContactInformation(BaseModel):
    email: str = Field(default="")
    phone: str = Field(default="")
    website: str = Field(default="")
    street_address: str = Field(default="")
    city: str = Field(default="")
    state: str = Field(default="")
    postal_code: str = Field(default="")
    emergency_contact: str = Field(default="")


class OperatingHoursEntry(BaseModel):
    day_of_week: Literal[
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ]
    open_time: str = Field(default="09:00")
    close_time: str = Field(default="17:00")
    is_closed: bool = Field(default=False)
    notes: str = Field(default="")


class DistributionLocation(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    address: str = Field(default="")
    capacity: int = Field(default=100, ge=0)
    accessibility_notes: str = Field(default="")
    active: bool = Field(default=True)


class DistributionSchedule(BaseModel):
    id: str = Field(..., min_length=1)
    location_id: str = Field(..., min_length=1)
    day_of_week: Literal[
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    ]
    start_time: str = Field(default="09:00")
    end_time: str = Field(default="12:00")
    frequency: Literal["weekly", "biweekly", "monthly", "ad_hoc"] = Field(
        default="weekly"
    )
    max_households: int = Field(default=100, ge=1)
    walk_in_enabled: bool = Field(default=True)
    active: bool = Field(default=True)


class InventoryCategory(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    code: str = Field(..., min_length=1)
    temperature_zone: Literal["ambient", "refrigerated", "frozen"] = Field(
        default="ambient"
    )
    requires_expiration: bool = Field(default=True)
    active: bool = Field(default=True)


class StorageLocation(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    code: str = Field(..., min_length=1)
    temperature_zone: Literal["ambient", "refrigerated", "frozen"] = Field(
        default="ambient"
    )
    capacity_units: int = Field(default=500, ge=0)
    active: bool = Field(default=True)


class LanguageSettings(BaseModel):
    default_language: str = Field(default="en", min_length=2)
    supported_languages: list[str] = Field(default_factory=lambda: ["en"])
    bilingual_notices_enabled: bool = Field(default=False)


class OperationalPolicies(BaseModel):
    walk_in_allowed: bool = Field(default=True)
    appointment_required: bool = Field(default=False)
    id_required: bool = Field(default=False)
    household_visit_limit_per_month: int = Field(default=4, ge=0)
    proxy_pickup_allowed: bool = Field(default=True)
    data_retention_days: int = Field(default=365, ge=30)
    custom_policies: dict[str, Any] = Field(default_factory=dict)


class OrganizationConfig(BaseModel):
    profile: OrganizationProfile = Field(default_factory=OrganizationProfile)
    branding: OrganizationBranding = Field(default_factory=OrganizationBranding)
    contact: ContactInformation = Field(default_factory=ContactInformation)
    operating_hours: list[OperatingHoursEntry] = Field(default_factory=list)
    distribution_locations: list[DistributionLocation] = Field(default_factory=list)
    distribution_schedules: list[DistributionSchedule] = Field(default_factory=list)
    inventory_categories: list[InventoryCategory] = Field(default_factory=list)
    storage_locations: list[StorageLocation] = Field(default_factory=list)
    language: LanguageSettings = Field(default_factory=LanguageSettings)
    policies: OperationalPolicies = Field(default_factory=OperationalPolicies)
    version: int = Field(default=1, ge=1)
    updated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_by: str = Field(default="system")


class ConfigAuditEntry(BaseModel):
    audit_id: str
    timestamp: str
    actor_id: str
    actor_role: str
    action: str
    changed_sections: list[str]
    previous_version: int
    new_version: int
    reason: str = ""
    diff: dict[str, Any] = Field(default_factory=dict)


class ValidationIssue(BaseModel):
    field: str
    severity: Literal["error", "warning"]
    message: str


class ValidationResult(BaseModel):
    valid: bool
    issues: list[ValidationIssue] = Field(default_factory=list)


def validate_organization_config(config: OrganizationConfig) -> ValidationResult:
    """Validate an organization configuration for consistency and correctness."""
    issues: list[ValidationIssue] = []

    # 1. Time zone validation
    try:
        ZoneInfo(config.profile.time_zone)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        issues.append(
            ValidationIssue(
                field="profile.time_zone",
                severity="error",
                message=f"Invalid IANA time zone: '{config.profile.time_zone}'.",
            )
        )

    # 2. Branding hex colors
    for color_field in ("primary_color", "secondary_color", "accent_color"):
        val = getattr(config.branding, color_field)
        if not HEX_COLOR_RE.match(val):
            issues.append(
                ValidationIssue(
                    field=f"branding.{color_field}",
                    severity="error",
                    message=f"Color '{val}' must be a valid 6-digit hex code (e.g. #1B4965).",
                )
            )

    # 3. Operating hours
    seen_days: set[str] = set()
    for idx, entry in enumerate(config.operating_hours):
        if entry.day_of_week in seen_days:
            issues.append(
                ValidationIssue(
                    field=f"operating_hours[{idx}].day_of_week",
                    severity="error",
                    message=f"Duplicate operating hours entry for '{entry.day_of_week}'.",
                )
            )
        seen_days.add(entry.day_of_week)
        if not entry.is_closed:
            if not TIME_HHMM_RE.match(entry.open_time):
                issues.append(
                    ValidationIssue(
                        field=f"operating_hours[{idx}].open_time",
                        severity="error",
                        message=f"Invalid open_time '{entry.open_time}' (expected HH:MM).",
                    )
                )
            if not TIME_HHMM_RE.match(entry.close_time):
                issues.append(
                    ValidationIssue(
                        field=f"operating_hours[{idx}].close_time",
                        severity="error",
                        message=f"Invalid close_time '{entry.close_time}' (expected HH:MM).",
                    )
                )
            if (
                TIME_HHMM_RE.match(entry.open_time)
                and TIME_HHMM_RE.match(entry.close_time)
                and entry.open_time >= entry.close_time
            ):
                issues.append(
                    ValidationIssue(
                        field=f"operating_hours[{idx}]",
                        severity="error",
                        message=(
                            f"open_time ({entry.open_time}) must be earlier than "
                            f"close_time ({entry.close_time}) on {entry.day_of_week}."
                        ),
                    )
                )

    # 4. Distribution locations uniqueness
    location_ids: set[str] = set()
    for idx, loc in enumerate(config.distribution_locations):
        if loc.id in location_ids:
            issues.append(
                ValidationIssue(
                    field=f"distribution_locations[{idx}].id",
                    severity="error",
                    message=f"Duplicate distribution location id '{loc.id}'.",
                )
            )
        location_ids.add(loc.id)

    # 5. Distribution schedules referential integrity & times
    schedule_ids: set[str] = set()
    for idx, sched in enumerate(config.distribution_schedules):
        if sched.id in schedule_ids:
            issues.append(
                ValidationIssue(
                    field=f"distribution_schedules[{idx}].id",
                    severity="error",
                    message=f"Duplicate distribution schedule id '{sched.id}'.",
                )
            )
        schedule_ids.add(sched.id)
        if sched.location_id not in location_ids:
            issues.append(
                ValidationIssue(
                    field=f"distribution_schedules[{idx}].location_id",
                    severity="error",
                    message=f"Unknown distribution location_id '{sched.location_id}'.",
                )
            )
        if not TIME_HHMM_RE.match(sched.start_time) or not TIME_HHMM_RE.match(
            sched.end_time
        ):
            issues.append(
                ValidationIssue(
                    field=f"distribution_schedules[{idx}]",
                    severity="error",
                    message="Schedule start_time and end_time must be in HH:MM format.",
                )
            )
        elif sched.start_time >= sched.end_time:
            issues.append(
                ValidationIssue(
                    field=f"distribution_schedules[{idx}]",
                    severity="error",
                    message=(
                        f"Schedule start_time ({sched.start_time}) must be earlier "
                        f"than end_time ({sched.end_time})."
                    ),
                )
            )

    # 6. Inventory categories uniqueness
    cat_ids: set[str] = set()
    cat_codes: set[str] = set()
    for idx, cat in enumerate(config.inventory_categories):
        if cat.id in cat_ids:
            issues.append(
                ValidationIssue(
                    field=f"inventory_categories[{idx}].id",
                    severity="error",
                    message=f"Duplicate inventory category id '{cat.id}'.",
                )
            )
        cat_ids.add(cat.id)
        code_norm = cat.code.upper()
        if code_norm in cat_codes:
            issues.append(
                ValidationIssue(
                    field=f"inventory_categories[{idx}].code",
                    severity="error",
                    message=f"Duplicate inventory category code '{cat.code}'.",
                )
            )
        cat_codes.add(code_norm)

    # 7. Storage locations uniqueness
    stor_ids: set[str] = set()
    stor_codes: set[str] = set()
    for idx, stor in enumerate(config.storage_locations):
        if stor.id in stor_ids:
            issues.append(
                ValidationIssue(
                    field=f"storage_locations[{idx}].id",
                    severity="error",
                    message=f"Duplicate storage location id '{stor.id}'.",
                )
            )
        stor_ids.add(stor.id)
        code_norm = stor.code.upper()
        if code_norm in stor_codes:
            issues.append(
                ValidationIssue(
                    field=f"storage_locations[{idx}].code",
                    severity="error",
                    message=f"Duplicate storage location code '{stor.code}'.",
                )
            )
        stor_codes.add(code_norm)

    # 8. Language settings consistency
    if config.language.default_language not in config.language.supported_languages:
        issues.append(
            ValidationIssue(
                field="language.default_language",
                severity="error",
                message=(
                    f"default_language '{config.language.default_language}' "
                    "must be included in supported_languages."
                ),
            )
        )

    # 9. Policy consistency warnings/errors
    if config.policies.appointment_required and config.policies.walk_in_allowed:
        issues.append(
            ValidationIssue(
                field="policies",
                severity="warning",
                message="Both appointment_required and walk_in_allowed are enabled.",
            )
        )

    has_errors = any(issue.severity == "error" for issue in issues)
    return ValidationResult(valid=not has_errors, issues=issues)
