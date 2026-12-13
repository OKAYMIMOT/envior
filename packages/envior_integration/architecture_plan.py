"""Capability discovery and reuse-first architecture planning for ENVIOR integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import uuid

from packages.envior_integration.request_contract import EngineeringRequest


class ElementDisposition(str, Enum):
    """How an architecture plan element is sourced."""

    REUSED = "reused"
    ADAPTED = "adapted"
    GENERATED = "generated"


_MATURITY_ORDER = {"L0": 0, "L1": 1, "L2": 2, "L3": 3, "L4": 4, "L5": 5}


@dataclass(frozen=True)
class CapabilityRecord:
    """An ENVIOR capability catalog entry with provenance and license metadata."""

    capability_id: str
    name: str
    version: str
    maturity_level: str
    license_id: str
    source_commit: str
    provenance_uri: str
    tags: tuple[str, ...] = ()
    compatible_with: tuple[str, ...] = ()
    incompatible_with: tuple[str, ...] = ()


@dataclass(frozen=True)
class CompatibilityFinding:
    """Compatibility check result between two capabilities."""

    source_capability_id: str
    target_capability_id: str
    compatible: bool
    reason: str
    evidence_ref: str


@dataclass(frozen=True)
class PlanElement:
    """A single element in an architecture plan with provenance and evidence."""

    element_id: str
    name: str
    disposition: ElementDisposition
    capability_id: str | None
    license_id: str | None
    source_commit: str | None
    provenance_uri: str | None
    evidence: tuple[str, ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class ArchitecturePlan:
    """Reuse-first architecture plan produced from ENVIOR's capability catalog."""

    plan_id: str
    request_id: str
    problem: str
    elements: tuple[PlanElement, ...]
    compatibility_findings: tuple[CompatibilityFinding, ...] = ()
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def reused_elements(self) -> tuple[PlanElement, ...]:
        return tuple(e for e in self.elements if e.disposition == ElementDisposition.REUSED)

    @property
    def adapted_elements(self) -> tuple[PlanElement, ...]:
        return tuple(e for e in self.elements if e.disposition == ElementDisposition.ADAPTED)

    @property
    def generated_elements(self) -> tuple[PlanElement, ...]:
        return tuple(e for e in self.elements if e.disposition == ElementDisposition.GENERATED)

    @property
    def has_incompatibilities(self) -> bool:
        return any(not f.compatible for f in self.compatibility_findings)


class CapabilityCatalog:
    """In-memory view of ENVIOR's capability catalog for discovery."""

    def __init__(self, records: list[CapabilityRecord] | None = None) -> None:
        self._records: dict[str, CapabilityRecord] = {}
        for rec in records or []:
            self.register(rec)

    def register(self, record: CapabilityRecord) -> None:
        self._records[record.capability_id] = record

    def get(self, capability_id: str) -> CapabilityRecord | None:
        return self._records.get(capability_id)

    def search(
        self,
        tags: list[str] | tuple[str, ...],
        min_maturity: str = "L0",
    ) -> list[CapabilityRecord]:
        """Return matching capabilities ordered by maturity descending."""
        min_rank = _MATURITY_ORDER.get(min_maturity, 0)
        wanted = {t.lower() for t in tags}
        matches: list[CapabilityRecord] = []
        for rec in self._records.values():
            if _MATURITY_ORDER.get(rec.maturity_level, 0) < min_rank:
                continue
            rec_tags = {t.lower() for t in rec.tags}
            if wanted and not (wanted & rec_tags):
                continue
            matches.append(rec)
        matches.sort(
            key=lambda r: (_MATURITY_ORDER.get(r.maturity_level, 0), r.capability_id),
            reverse=True,
        )
        return matches


class ArchitecturePlanner:
    """Produces reuse-first architecture plans from an EngineeringRequest and catalog."""

    def build_plan(
        self,
        request: EngineeringRequest,
        required_components: list[dict[str, object]],
        catalog: CapabilityCatalog,
        min_maturity: str = "L0",
    ) -> ArchitecturePlan:
        elements: list[PlanElement] = []
        selected_records: list[CapabilityRecord] = []

        for comp in required_components:
            name = str(comp.get("name", "unnamed-component"))
            tags = [str(t) for t in (comp.get("tags") or [])]
            prefer_adapt = bool(comp.get("prefer_adapt", False))

            matches = catalog.search(tags=tags, min_maturity=min_maturity)
            if matches:
                chosen = matches[0]
                selected_records.append(chosen)
                disposition = (
                    ElementDisposition.ADAPTED
                    if prefer_adapt
                    else ElementDisposition.REUSED
                )
                evidence = (
                    f"catalog:{chosen.capability_id}",
                    f"maturity:{chosen.maturity_level}",
                    f"license:{chosen.license_id}",
                    f"commit:{chosen.source_commit}",
                )
                elements.append(
                    PlanElement(
                        element_id=f"el-{uuid.uuid4().hex[:8]}",
                        name=name,
                        disposition=disposition,
                        capability_id=chosen.capability_id,
                        license_id=chosen.license_id,
                        source_commit=chosen.source_commit,
                        provenance_uri=chosen.provenance_uri,
                        evidence=evidence,
                        notes=(
                            "Adapted from catalog capability"
                            if prefer_adapt
                            else "Reused directly from catalog"
                        ),
                    )
                )
            else:
                elements.append(
                    PlanElement(
                        element_id=f"el-{uuid.uuid4().hex[:8]}",
                        name=name,
                        disposition=ElementDisposition.GENERATED,
                        capability_id=None,
                        license_id=None,
                        source_commit=None,
                        provenance_uri=None,
                        evidence=("no_matching_catalog_capability",),
                        notes="No matching capability in catalog; requires generation",
                    )
                )

        findings = self._check_compatibility(selected_records)
        return ArchitecturePlan(
            plan_id=f"plan-{uuid.uuid4().hex[:10]}",
            request_id=request.request_id,
            problem=request.problem,
            elements=tuple(elements),
            compatibility_findings=tuple(findings),
        )

    def _check_compatibility(
        self, records: list[CapabilityRecord]
    ) -> list[CompatibilityFinding]:
        findings: list[CompatibilityFinding] = []
        for i, src in enumerate(records):
            for tgt in records[i + 1 :]:
                if (
                    tgt.capability_id in src.incompatible_with
                    or src.capability_id in tgt.incompatible_with
                ):
                    findings.append(
                        CompatibilityFinding(
                            source_capability_id=src.capability_id,
                            target_capability_id=tgt.capability_id,
                            compatible=False,
                            reason="Declared incompatible in capability metadata",
                            evidence_ref=f"compat:{src.capability_id}:{tgt.capability_id}",
                        )
                    )
                else:
                    findings.append(
                        CompatibilityFinding(
                            source_capability_id=src.capability_id,
                            target_capability_id=tgt.capability_id,
                            compatible=True,
                            reason="No incompatibility declared",
                            evidence_ref=f"compat:{src.capability_id}:{tgt.capability_id}",
                        )
                    )
        return findings
