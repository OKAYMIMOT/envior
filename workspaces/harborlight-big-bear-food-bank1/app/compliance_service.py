"""Service layer for PR QA-29 — USDA, TEFAP and Compliance Support."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from app.compliance_models import (
    LEGAL_COMPLIANCE_DISCLAIMER,
    ApplicabilityStatus,
    CivilRightsTrainingCreate,
    CivilRightsTrainingRecord,
    ComplianceNotice,
    DistributionRecord,
    DistributionRecordCreate,
    HouseholdDocumentationCreate,
    HouseholdDocumentationRecord,
    MonthlyComplianceReport,
    ProgramCode,
    ProgramDetermination,
    ProgramDeterminationUpdate,
    ProgramInventoryTag,
    ProgramInventoryTagCreate,
    RequirementMapping,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ComplianceService:
    """In-memory compliance registry, recordkeeping, reporting, and audit export service."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        now = _utcnow()
        self._programs: Dict[ProgramCode, ProgramDetermination] = {
            ProgramCode.TEFAP: ProgramDetermination(
                program_code=ProgramCode.TEFAP,
                program_name="The Emergency Food Assistance Program (TEFAP)",
                governing_body="USDA FNS / CDSS / CAPSBC",
                applicability=ApplicabilityStatus.PENDING_ORG_CONFIRMATION,
                rationale=(
                    "QA-23 identified regional CAPSBC TEFAP partnership in San Bernardino County; "
                    "site-level sub-recipient agreement must be confirmed by Big Bear Food Bank."
                ),
                agreement_reference="Pending CAPSBC Sub-Recipient Agreement confirmation",
                retention_years=3,
                updated_by="qa-23-baseline",
                updated_at=now,
            ),
            ProgramCode.USDA_COMMODITY: ProgramDetermination(
                program_code=ProgramCode.USDA_COMMODITY,
                program_name="USDA Foods / Commodity Distribution",
                governing_body="USDA FNS / CDSS",
                applicability=ApplicabilityStatus.PENDING_ORG_CONFIRMATION,
                rationale="Applies when USDA commodity lots are received via CAPSBC or state agency.",
                agreement_reference="Pending organization confirmation",
                retention_years=3,
                updated_by="qa-23-baseline",
                updated_at=now,
            ),
            ProgramCode.CSFP: ProgramDetermination(
                program_code=ProgramCode.CSFP,
                program_name="Commodity Supplemental Food Program (CSFP / Senior Box)",
                governing_body="USDA FNS / CDSS",
                applicability=ApplicabilityStatus.NOT_APPLICABLE,
                rationale=(
                    "Not confirmed in QA-23 for Big Bear Food Bank; marked not applicable until "
                    "organization confirms CSFP enrollment."
                ),
                agreement_reference=None,
                retention_years=3,
                updated_by="qa-23-baseline",
                updated_at=now,
            ),
            ProgramCode.CALFOOD: ProgramDetermination(
                program_code=ProgramCode.CALFOOD,
                program_name="California Food Assistance / CalFood",
                governing_body="CDSS / CA Association of Food Banks",
                applicability=ApplicabilityStatus.PENDING_ORG_CONFIRMATION,
                rationale="State-funded food procurement; requires site confirmation.",
                agreement_reference="Pending organization confirmation",
                retention_years=3,
                updated_by="qa-23-baseline",
                updated_at=now,
            ),
            ProgramCode.PRIVATE_DONATION: ProgramDetermination(
                program_code=ProgramCode.PRIVATE_DONATION,
                program_name="Private & Community Food Donations (Good Samaritan Act)",
                governing_body="Federal Bill Emerson Good Samaritan Act / CA AB 1219",
                applicability=ApplicabilityStatus.APPLICABLE,
                rationale="Baseline community food rescue and local pantry distributions.",
                agreement_reference="Good-faith donation handling policy",
                retention_years=3,
                updated_by="qa-23-baseline",
                updated_at=now,
            ),
        }

        self._requirements: List[RequirementMapping] = [
            RequirementMapping(
                requirement_id="COMP-01",
                program_code=ProgramCode.TEFAP,
                governing_reference="7 CFR Part 251 / CDSS TEFAP Manual",
                requirement_summary="Program applicability determination and sub-recipient agreement tracking.",
                feature_module="app/compliance_service.py",
                api_endpoint="GET/PUT /api/v1/compliance/programs",
                verification_method="Automated pytest + organization sign-off on program applicability.",
            ),
            RequirementMapping(
                requirement_id="COMP-02",
                program_code=ProgramCode.TEFAP,
                governing_reference="7 CFR § 251.5(b) — Income Self-Attestation",
                requirement_summary="Record household self-attestation without requiring proof of income.",
                feature_module="app/compliance_service.py",
                api_endpoint="POST /api/v1/compliance/household-docs",
                verification_method="Pytest verifies proof_of_income_required=True is rejected for TEFAP.",
            ),
            RequirementMapping(
                requirement_id="COMP-03",
                program_code=ProgramCode.TEFAP,
                governing_reference="7 CFR § 251.10(a) — Distribution & Reporting Records",
                requirement_summary="Track pseudonymous household distributions, headcount, and pounds for monthly aggregate reporting.",
                feature_module="app/compliance_service.py",
                api_endpoint="POST /api/v1/compliance/distributions, GET /api/v1/compliance/reports/monthly",
                verification_method="Pytest verifies aggregate counts, new vs. returning households, and total pounds.",
            ),
            RequirementMapping(
                requirement_id="COMP-04",
                program_code=ProgramCode.TEFAP,
                governing_reference="USDA FNS Instruction 113-1 — Civil Rights & Notices",
                requirement_summary="Track 'And Justice For All' notice posting (EN/ES) and annual staff civil rights training.",
                feature_module="app/compliance_service.py",
                api_endpoint="POST /api/v1/compliance/notices/{id}/verify, POST /api/v1/compliance/training",
                verification_method="Pytest verifies notice verification timestamps and training expiration checks.",
            ),
            RequirementMapping(
                requirement_id="COMP-05",
                program_code=ProgramCode.USDA_COMMODITY,
                governing_reference="7 CFR § 251.4 — Separate Commodity Identification",
                requirement_summary="Tag USDA/TEFAP inventory lots with program code, USDA material code, and storage location.",
                feature_module="app/compliance_service.py",
                api_endpoint="POST/GET /api/v1/compliance/inventory-tags",
                verification_method="Pytest verifies program-specific lot tagging and filtering.",
            ),
            RequirementMapping(
                requirement_id="COMP-06",
                program_code=ProgramCode.TEFAP,
                governing_reference="7 CFR § 251.10(a)(4) — 3-Year + Current Year Retention & Audit Export",
                requirement_summary="Maintain retention metadata and export JSON/CSV audit bundles without raw unnecessary PII.",
                feature_module="app/compliance_service.py",
                api_endpoint="GET /api/v1/compliance/retention, GET /api/v1/compliance/audit-export",
                verification_method="Pytest verifies JSON and CSV audit export schemas and disclaimer inclusion.",
            ),
        ]

        self._notices: Dict[str, ComplianceNotice] = {
            "NOTICE-AJFA-EN-ES": ComplianceNotice(
                notice_id="NOTICE-AJFA-EN-ES",
                program_code=ProgramCode.TEFAP,
                title="USDA 'And Justice For All' Non-Discrimination Poster (English & Spanish)",
                languages=["en", "es"],
                posted_location=None,
                verified_posted=False,
            ),
            "NOTICE-PRIVACY-EN-ES": ComplianceNotice(
                notice_id="NOTICE-PRIVACY-EN-ES",
                program_code=ProgramCode.PRIVATE_DONATION,
                title="Harborlight Beneficiary Privacy & Self-Attestation Notice (English & Spanish)",
                languages=["en", "es"],
                posted_location=None,
                verified_posted=False,
            ),
        }

        self._distributions: List[DistributionRecord] = []
        self._household_docs: List[HouseholdDocumentationRecord] = []
        self._training: List[CivilRightsTrainingRecord] = []
        self._inventory_tags: List[ProgramInventoryTag] = []

    def list_programs(self) -> List[ProgramDetermination]:
        return list(self._programs.values())

    def update_program_determination(
        self, program_code: ProgramCode, update: ProgramDeterminationUpdate
    ) -> ProgramDetermination:
        existing = self._programs[program_code]
        updated = existing.model_copy(
            update={
                "applicability": update.applicability,
                "rationale": update.rationale,
                "agreement_reference": update.agreement_reference,
                "retention_years": update.retention_years,
                "updated_by": update.updated_by,
                "updated_at": _utcnow(),
            }
        )
        self._programs[program_code] = updated
        return updated

    def list_requirement_mappings(
        self, program_code: Optional[ProgramCode] = None
    ) -> List[RequirementMapping]:
        if program_code is None:
            return list(self._requirements)
        return [r for r in self._requirements if r.program_code == program_code]

    def _ensure_program_enabled(self, program_code: ProgramCode) -> None:
        prog = self._programs[program_code]
        if prog.applicability == ApplicabilityStatus.NOT_APPLICABLE:
            raise ValueError(
                f"Program '{program_code.value}' is marked not_applicable; "
                "update program determination before recording operational data."
            )

    def record_distribution(self, payload: DistributionRecordCreate) -> DistributionRecord:
        self._ensure_program_enabled(payload.program_code)
        rec = DistributionRecord(
            id=f"DIST-{uuid.uuid4().hex[:8].upper()}",
            recorded_at=_utcnow(),
            **payload.model_dump(),
        )
        self._distributions.append(rec)
        return rec

    def list_distributions(
        self, program_code: Optional[ProgramCode] = None, period: Optional[str] = None
    ) -> List[DistributionRecord]:
        items = self._distributions
        if program_code is not None:
            items = [d for d in items if d.program_code == program_code]
        if period is not None:
            items = [d for d in items if d.distribution_date.strftime("%Y-%m") == period]
        return list(items)

    def record_household_doc(
        self, payload: HouseholdDocumentationCreate
    ) -> HouseholdDocumentationRecord:
        self._ensure_program_enabled(payload.program_code)
        if payload.program_code == ProgramCode.TEFAP and payload.proof_of_income_required:
            raise ValueError(
                "TEFAP uses income self-attestation only; proof_of_income_required cannot be True."
            )
        rec = HouseholdDocumentationRecord(
            id=f"HDOC-{uuid.uuid4().hex[:8].upper()}",
            verified_at=_utcnow(),
            **payload.model_dump(),
        )
        self._household_docs.append(rec)
        return rec

    def list_household_docs(
        self, program_code: Optional[ProgramCode] = None
    ) -> List[HouseholdDocumentationRecord]:
        if program_code is None:
            return list(self._household_docs)
        return [d for d in self._household_docs if d.program_code == program_code]

    def list_notices(self, program_code: Optional[ProgramCode] = None) -> List[ComplianceNotice]:
        notices = list(self._notices.values())
        if program_code is not None:
            notices = [n for n in notices if n.program_code == program_code]
        return notices

    def verify_notice(
        self, notice_id: str, posted_location: str, verified_by: str
    ) -> ComplianceNotice:
        if notice_id not in self._notices:
            raise KeyError(f"Notice '{notice_id}' not found")
        existing = self._notices[notice_id]
        updated = existing.model_copy(
            update={
                "posted_location": posted_location,
                "verified_posted": True,
                "last_verified_at": _utcnow(),
                "verified_by": verified_by,
            }
        )
        self._notices[notice_id] = updated
        return updated

    def record_civil_rights_training(
        self, payload: CivilRightsTrainingCreate
    ) -> CivilRightsTrainingRecord:
        if payload.expires_date < payload.completed_date:
            raise ValueError("expires_date cannot be earlier than completed_date")
        rec = CivilRightsTrainingRecord(
            id=f"CRT-{uuid.uuid4().hex[:8].upper()}",
            recorded_at=_utcnow(),
            **payload.model_dump(),
        )
        self._training.append(rec)
        return rec

    def list_civil_rights_training(
        self, active_on: Optional[date] = None
    ) -> List[CivilRightsTrainingRecord]:
        if active_on is None:
            return list(self._training)
        return [
            t
            for t in self._training
            if t.completed_date <= active_on <= t.expires_date
        ]

    def tag_program_inventory(self, payload: ProgramInventoryTagCreate) -> ProgramInventoryTag:
        self._ensure_program_enabled(payload.program_code)
        rec = ProgramInventoryTag(
            id=f"PTAG-{uuid.uuid4().hex[:8].upper()}",
            tagged_at=_utcnow(),
            **payload.model_dump(),
        )
        self._inventory_tags.append(rec)
        return rec

    def list_program_inventory(
        self, program_code: Optional[ProgramCode] = None
    ) -> List[ProgramInventoryTag]:
        if program_code is None:
            return list(self._inventory_tags)
        return [t for t in self._inventory_tags if t.program_code == program_code]

    def get_retention_policy(self) -> Dict[str, Any]:
        return {
            "standard_rule": "Minimum 3 federal fiscal years plus current year for USDA/TEFAP records (7 CFR § 251.10(a)(4)).",
            "programs": [
                {
                    "program_code": p.program_code.value,
                    "applicability": p.applicability.value,
                    "retention_years": p.retention_years,
                }
                for p in self._programs.values()
            ],
            "disclaimer": LEGAL_COMPLIANCE_DISCLAIMER,
        }

    def generate_monthly_report(
        self, program_code: ProgramCode, period: str
    ) -> MonthlyComplianceReport:
        prog = self._programs[program_code]
        dists = self.list_distributions(program_code=program_code, period=period)
        unique_hh = {d.household_code for d in dists}
        new_hh = sum(1 for d in dists if d.is_new_household)
        returning_hh = len(dists) - new_hh
        total_individuals = sum(d.household_size for d in dists)
        total_pounds = round(sum(d.pounds_distributed for d in dists), 3)

        tags = self.list_program_inventory(program_code=program_code)
        tagged_pounds = round(sum(t.pounds for t in tags), 3)

        notices = self.list_notices(program_code=program_code)
        notices_verified = sum(1 for n in notices if n.verified_posted)

        today = date.today()
        current_training = [
            t
            for t in self._training
            if t.program_code == program_code and t.completed_date <= today <= t.expires_date
        ]

        return MonthlyComplianceReport(
            program_code=program_code,
            period=period,
            applicability=prog.applicability,
            total_distributions=len(dists),
            unique_households=len(unique_hh),
            new_households=new_hh,
            returning_households=returning_hh,
            total_individuals_served=total_individuals,
            total_pounds_distributed=total_pounds,
            tagged_inventory_lots=len(tags),
            tagged_inventory_pounds=tagged_pounds,
            notices_verified=notices_verified,
            notices_total=len(notices),
            staff_with_current_training=len(current_training),
            generated_at=_utcnow(),
        )

    def export_audit_json(
        self, program_code: Optional[ProgramCode] = None, period: Optional[str] = None
    ) -> Dict[str, Any]:
        return {
            "exported_at": _utcnow().isoformat(),
            "filter": {
                "program_code": program_code.value if program_code else "all",
                "period": period or "all",
            },
            "disclaimer": LEGAL_COMPLIANCE_DISCLAIMER,
            "programs": [p.model_dump(mode="json") for p in self.list_programs()],
            "requirement_mappings": [
                r.model_dump(mode="json") for r in self.list_requirement_mappings(program_code)
            ],
            "distributions": [
                d.model_dump(mode="json") for d in self.list_distributions(program_code, period)
            ],
            "household_documentation": [
                h.model_dump(mode="json") for h in self.list_household_docs(program_code)
            ],
            "notices": [n.model_dump(mode="json") for n in self.list_notices(program_code)],
            "civil_rights_training": [
                t.model_dump(mode="json") for t in self.list_civil_rights_training()
            ],
            "program_inventory_tags": [
                tag.model_dump(mode="json") for tag in self.list_program_inventory(program_code)
            ],
        }

    def export_audit_csv(
        self, program_code: Optional[ProgramCode] = None, period: Optional[str] = None
    ) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "record_id",
                "distribution_date",
                "program_code",
                "site_name",
                "household_code",
                "household_size",
                "is_new_household",
                "pounds_distributed",
                "residency_attested",
                "income_self_attested",
                "proxy_pickup",
                "recorded_by",
            ]
        )
        for d in self.list_distributions(program_code, period):
            writer.writerow(
                [
                    d.id,
                    d.distribution_date.isoformat(),
                    d.program_code.value,
                    d.site_name,
                    d.household_code,
                    d.household_size,
                    d.is_new_household,
                    d.pounds_distributed,
                    d.residency_attested,
                    d.income_self_attested,
                    d.proxy_pickup,
                    d.recorded_by,
                ]
            )
        return buf.getvalue()


compliance_service = ComplianceService()
