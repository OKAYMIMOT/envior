"""P10-03 — Software Supply-Chain Intelligence Engine.

Provides continuous awareness of dependency vulnerabilities, license changes,
upstream releases, breaking changes, maintainer activity, abandoned projects,
compromised packages and suspicious releases, deterministic SBOM generation,
provenance attestations, and reproducible build metadata.

Material upstream changes automatically update affected catalog capability
confidence, block compromised/restricted capabilities, and open review triggers.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from packages.common_models.security_verification import SeverityLevel
from packages.common_models.supply_chain_intelligence import (
    AttestationStatus,
    CatalogStatus,
    DependencyHealthScore,
    DependencyRef,
    GenerateSBOMRequest,
    IngestVulnerabilityRequest,
    LicenseRisk,
    MaintainerProfile,
    ProvenanceAttestation,
    RecordLicenseChangeRequest,
    RecordMaintainerActivityRequest,
    RecordProvenanceRequest,
    RecordReleaseEventRequest,
    RecordReproducibleBuildRequest,
    RegisterCapabilityRequest,
    ReproducibleBuildMetadata,
    ResolveReviewRequest,
    ReviewStatus,
    ReviewTrigger,
    SBOMComponent,
    SBOMDocument,
    SBOMFormat,
    SignalType,
    SupplyChainImpactReport,
    SupplyChainSignal,
    TrackedCapability,
)
from workers.intelligence.quality_scoring import BLOCKED_LICENSES, PERMISSIVE_LICENSES

_SHA256_HEX_RE = re.compile(r"^(?:sha256:)?[0-9a-fA-F]{64}$")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_SEMVER_MAJOR_RE = re.compile(r"^v?(\d+)\.")

_WEAK_COPYLEFT_LICENSES: frozenset[str] = frozenset(
    {"LGPL-2.1", "LGPL-3.0", "MPL-2.0", "EPL-2.0", "CDDL-1.0"}
)
_PERMISSIVE_LOWER: frozenset[str] = frozenset(lic.lower() for lic in PERMISSIVE_LICENSES)
_BLOCKED_LOWER: frozenset[str] = frozenset(lic.lower() for lic in BLOCKED_LICENSES)
_WEAK_COPYLEFT_LOWER: frozenset[str] = frozenset(lic.lower() for lic in _WEAK_COPYLEFT_LICENSES)

_VULNERABILITY_PENALTIES: dict[SeverityLevel, float] = {
    SeverityLevel.CRITICAL: 0.45,
    SeverityLevel.HIGH: 0.30,
    SeverityLevel.MEDIUM: 0.15,
    SeverityLevel.LOW: 0.05,
    SeverityLevel.INFO: 0.0,
}

_STATUS_PRIORITY: dict[CatalogStatus, int] = {
    CatalogStatus.HEALTHY: 0,
    CatalogStatus.DEGRADED: 1,
    CatalogStatus.REVIEW_REQUIRED: 2,
    CatalogStatus.BLOCKED: 3,
}


class SupplyChainError(Exception):
    """Base error for supply-chain intelligence operations."""


class SupplyChainNotFoundError(SupplyChainError):
    """Raised when a requested capability, review, or resource does not exist."""


class SupplyChainConflictError(SupplyChainError):
    """Raised when attempting to register a duplicate capability ID."""


class SupplyChainValidationError(SupplyChainError):
    """Raised when an input fails supply-chain validation."""


def classify_license(license_id: str) -> LicenseRisk:
    """Classify an SPDX license identifier using ENVIOR policy sets."""
    normalized = license_id.strip().lower()
    if normalized in _BLOCKED_LOWER:
        return LicenseRisk.RESTRICTED_BLOCKED
    if normalized in _PERMISSIVE_LOWER:
        return LicenseRisk.PERMISSIVE
    if normalized in _WEAK_COPYLEFT_LOWER:
        return LicenseRisk.WEAK_COPYLEFT
    return LicenseRisk.UNKNOWN


def _build_purl(dep: DependencyRef) -> str:
    if dep.purl.strip():
        return dep.purl.strip()
    eco = dep.ecosystem.strip().lower()
    name = dep.name.strip().lower()
    return f"pkg:{eco}/{name}@{dep.version.strip()}"


def _is_major_bump(old_version: str, new_version: str) -> bool:
    old_m = _SEMVER_MAJOR_RE.match(old_version.strip())
    new_m = _SEMVER_MAJOR_RE.match(new_version.strip())
    if not old_m or not new_m:
        return False
    return int(new_m.group(1)) > int(old_m.group(1))


def _clamp_confidence(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 4)


def _merge_status(current: CatalogStatus, candidate: CatalogStatus) -> CatalogStatus:
    if _STATUS_PRIORITY[candidate] >= _STATUS_PRIORITY[current]:
        return candidate
    return current


class SupplyChainIntelligenceEngine:
    """In-memory deterministic engine for software supply-chain intelligence."""

    def __init__(self) -> None:
        self._capabilities: dict[str, TrackedCapability] = {}
        self._signals: dict[str, SupplyChainSignal] = {}
        self._reviews: dict[str, ReviewTrigger] = {}
        self._sboms: dict[str, list[SBOMDocument]] = {}
        self._maintainer_profiles: dict[tuple[str, str], MaintainerProfile] = {}

    # ------------------------------------------------------------------
    # Capability registry
    # ------------------------------------------------------------------
    def register_capability(self, request: RegisterCapabilityRequest) -> TrackedCapability:
        """Enroll a catalog capability into continuous supply-chain monitoring."""
        if request.capability_id in self._capabilities:
            raise SupplyChainConflictError(
                f"Capability '{request.capability_id}' is already registered."
            )

        status = CatalogStatus.HEALTHY
        confidence = request.base_confidence
        blocked_reasons: list[str] = []

        if classify_license(request.license_id) == LicenseRisk.RESTRICTED_BLOCKED:
            status = CatalogStatus.BLOCKED
            confidence = _clamp_confidence(confidence - 0.50)
            blocked_reasons.append(f"Blocked capability license: {request.license_id}")

        for dep in request.dependencies:
            if classify_license(dep.license_id) == LicenseRisk.RESTRICTED_BLOCKED:
                status = CatalogStatus.BLOCKED
                confidence = _clamp_confidence(confidence - 0.50)
                blocked_reasons.append(
                    f"Blocked dependency license on {dep.name}: {dep.license_id}"
                )

        capability = TrackedCapability(
            capability_id=request.capability_id,
            name=request.name,
            version=request.version,
            ecosystem=request.ecosystem.lower(),
            license_id=request.license_id,
            source_repo=request.source_repo,
            source_commit=request.source_commit,
            maturity_level=request.maturity_level,
            base_confidence=request.base_confidence,
            current_confidence=confidence,
            status=status,
            dependencies=list(request.dependencies),
            blocked_reasons=blocked_reasons,
        )
        self._capabilities[capability.capability_id] = capability
        self._sboms[capability.capability_id] = []
        return capability

    def get_capability(self, capability_id: str) -> TrackedCapability:
        """Retrieve a tracked capability by ID."""
        cap = self._capabilities.get(capability_id)
        if cap is None:
            raise SupplyChainNotFoundError(f"Capability '{capability_id}' not found.")
        return cap

    def list_capabilities(
        self, *, status_filter: CatalogStatus | None = None
    ) -> list[TrackedCapability]:
        """List all tracked capabilities, optionally filtered by status."""
        caps = list(self._capabilities.values())
        if status_filter is not None:
            caps = [c for c in caps if c.status == status_filter]
        return caps

    # ------------------------------------------------------------------
    # SBOM generation
    # ------------------------------------------------------------------
    def generate_sbom(
        self, capability_id: str, request: GenerateSBOMRequest | None = None
    ) -> SBOMDocument:
        """Generate a deterministic CycloneDX or SPDX SBOM for a capability."""
        cap = self.get_capability(capability_id)
        fmt = request.format if request is not None else SBOMFormat.CYCLONEDX_JSON
        spec_version = "1.5" if fmt == SBOMFormat.CYCLONEDX_JSON else "2.3"

        components = [
            SBOMComponent(
                name=dep.name,
                version=dep.version,
                ecosystem=dep.ecosystem.lower(),
                purl=_build_purl(dep),
                license_id=dep.license_id,
                sha256=dep.sha256,
                direct=dep.direct,
            )
            for dep in sorted(cap.dependencies, key=lambda d: (d.ecosystem.lower(), d.name.lower()))
        ]

        canonical_payload = {
            "capability_id": cap.capability_id,
            "capability_version": cap.version,
            "format": fmt.value,
            "spec_version": spec_version,
            "components": [c.model_dump(mode="json") for c in components],
        }
        digest = hashlib.sha256(
            json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        sbom = SBOMDocument(
            sbom_id=f"sbom-{uuid.uuid4().hex[:12]}",
            capability_id=cap.capability_id,
            capability_version=cap.version,
            format=fmt,
            spec_version=spec_version,
            components=components,
            content_sha256=digest,
        )
        self._sboms.setdefault(cap.capability_id, []).append(sbom)
        cap.latest_sbom_id = sbom.sbom_id
        cap.updated_at = datetime.now(UTC)
        return sbom

    def list_sboms(self, capability_id: str) -> list[SBOMDocument]:
        """Return all SBOM documents generated for a capability."""
        self.get_capability(capability_id)
        return list(self._sboms.get(capability_id, []))

    # ------------------------------------------------------------------
    # Provenance attestations & reproducible builds
    # ------------------------------------------------------------------
    def record_provenance(
        self, capability_id: str, request: RecordProvenanceRequest
    ) -> tuple[ProvenanceAttestation, SupplyChainImpactReport | None]:
        """Attach a provenance attestation and verify digest/commit/signature."""
        cap = self.get_capability(capability_id)
        digest_valid = bool(_SHA256_HEX_RE.match(request.subject_digest.strip()))
        commit_valid = bool(_COMMIT_SHA_RE.match(request.source_commit.strip()))

        if digest_valid and commit_valid and request.signature_verified:
            att_status = AttestationStatus.VERIFIED
        elif not digest_valid or not commit_valid:
            att_status = AttestationStatus.INVALID
        else:
            att_status = AttestationStatus.UNVERIFIED

        attestation = ProvenanceAttestation(
            attestation_id=f"att-{uuid.uuid4().hex[:12]}",
            capability_id=cap.capability_id,
            subject_name=request.subject_name,
            subject_version=request.subject_version,
            subject_digest=request.subject_digest,
            predicate_type=request.predicate_type,
            builder_id=request.builder_id,
            source_repo=request.source_repo,
            source_commit=request.source_commit,
            signature_verified=request.signature_verified,
            status=att_status,
        )
        cap.provenance = attestation
        cap.updated_at = datetime.now(UTC)

        if att_status == AttestationStatus.VERIFIED:
            return attestation, None

        severity = (
            SeverityLevel.HIGH
            if att_status == AttestationStatus.INVALID
            else SeverityLevel.MEDIUM
        )
        penalty = 0.30 if att_status == AttestationStatus.INVALID else 0.15
        signal = SupplyChainSignal(
            signal_id=f"sig-{uuid.uuid4().hex[:12]}",
            signal_type=SignalType.PROVENANCE_FAILURE,
            package_name=cap.name,
            ecosystem=cap.ecosystem,
            severity=severity,
            title=f"Provenance attestation {att_status.value} for {cap.name}",
            summary=(
                f"digest_valid={digest_valid}, commit_valid={commit_valid}, "
                f"signature_verified={request.signature_verified}"
            ),
            source_evidence=attestation.attestation_id,
            material=True,
        )
        report = self._apply_signal_to_capabilities(
            signal=signal,
            capabilities=[cap],
            penalty=penalty,
            block_capability=(att_status == AttestationStatus.INVALID),
            trigger_review=True,
            block_reason=(
                f"Invalid provenance attestation ({attestation.attestation_id})"
                if att_status == AttestationStatus.INVALID
                else ""
            ),
        )
        return attestation, report

    def record_reproducible_build(
        self, capability_id: str, request: RecordReproducibleBuildRequest
    ) -> tuple[ReproducibleBuildMetadata, SupplyChainImpactReport | None]:
        """Record reproducible build metadata and flag non-reproducible builds."""
        cap = self.get_capability(capability_id)
        metadata = ReproducibleBuildMetadata(
            build_id=f"bld-{uuid.uuid4().hex[:12]}",
            capability_id=cap.capability_id,
            source_commit=request.source_commit,
            builder_image_digest=request.builder_image_digest,
            lockfile_digest=request.lockfile_digest,
            output_digest=request.output_digest,
            hermetic=request.hermetic,
            verified_reproducible=request.verified_reproducible,
        )
        cap.reproducible_build = metadata
        cap.updated_at = datetime.now(UTC)

        if metadata.verified_reproducible and metadata.hermetic:
            return metadata, None

        signal = SupplyChainSignal(
            signal_id=f"sig-{uuid.uuid4().hex[:12]}",
            signal_type=SignalType.REPRODUCIBILITY_FAILURE,
            package_name=cap.name,
            ecosystem=cap.ecosystem,
            severity=SeverityLevel.MEDIUM,
            title=f"Non-reproducible or non-hermetic build for {cap.name}",
            summary=(
                f"hermetic={metadata.hermetic}, "
                f"verified_reproducible={metadata.verified_reproducible}"
            ),
            source_evidence=metadata.build_id,
            material=True,
        )
        report = self._apply_signal_to_capabilities(
            signal=signal,
            capabilities=[cap],
            penalty=0.10,
            block_capability=False,
            trigger_review=True,
        )
        return metadata, report

    # ------------------------------------------------------------------
    # Upstream signal ingestion & catalog impact propagation
    # ------------------------------------------------------------------
    def ingest_vulnerability(
        self, request: IngestVulnerabilityRequest
    ) -> SupplyChainImpactReport:
        """Ingest a vulnerability advisory and update affected capabilities."""
        material = request.severity in {
            SeverityLevel.CRITICAL,
            SeverityLevel.HIGH,
            SeverityLevel.MEDIUM,
        }
        signal = SupplyChainSignal(
            signal_id=f"sig-{uuid.uuid4().hex[:12]}",
            signal_type=SignalType.VULNERABILITY,
            package_name=request.package_name,
            ecosystem=request.ecosystem.lower(),
            affected_version_spec=request.affected_version_spec,
            severity=request.severity,
            title=request.title,
            summary=request.summary,
            advisory_id=request.advisory_id,
            source_evidence=request.source_evidence,
            material=material,
        )
        affected = self._find_affected_capabilities(request.package_name, request.ecosystem)
        penalty = _VULNERABILITY_PENALTIES[request.severity]
        block = request.severity == SeverityLevel.CRITICAL
        return self._apply_signal_to_capabilities(
            signal=signal,
            capabilities=affected,
            penalty=penalty,
            block_capability=block,
            trigger_review=material,
            block_reason=(
                f"Critical vulnerability {request.advisory_id} in {request.package_name}"
                if block
                else ""
            ),
        )

    def record_license_change(
        self, request: RecordLicenseChangeRequest
    ) -> SupplyChainImpactReport:
        """Record an upstream license change and block/review affected capabilities."""
        old_risk = classify_license(request.old_license)
        new_risk = classify_license(request.new_license)

        if new_risk == LicenseRisk.RESTRICTED_BLOCKED:
            severity = SeverityLevel.CRITICAL
            penalty = 0.50
            block = True
            material = True
        elif new_risk in {LicenseRisk.WEAK_COPYLEFT, LicenseRisk.UNKNOWN} and (
            old_risk != new_risk
        ):
            severity = SeverityLevel.HIGH
            penalty = 0.25
            block = False
            material = True
        else:
            severity = SeverityLevel.LOW
            penalty = 0.0
            block = False
            material = False

        signal = SupplyChainSignal(
            signal_id=f"sig-{uuid.uuid4().hex[:12]}",
            signal_type=SignalType.LICENSE_CHANGE,
            package_name=request.package_name,
            ecosystem=request.ecosystem.lower(),
            severity=severity,
            title=(
                f"License change on {request.package_name}: "
                f"{request.old_license} -> {request.new_license}"
            ),
            summary=f"License risk transitioned from {old_risk.value} to {new_risk.value}.",
            old_license=request.old_license,
            new_license=request.new_license,
            source_evidence=request.source_evidence,
            material=material,
        )
        affected = self._find_affected_capabilities(request.package_name, request.ecosystem)
        return self._apply_signal_to_capabilities(
            signal=signal,
            capabilities=affected,
            penalty=penalty,
            block_capability=block,
            trigger_review=material,
            block_reason=(
                f"Restricted license change on {request.package_name}: {request.new_license}"
                if block
                else ""
            ),
        )

    def record_release_event(
        self, request: RecordReleaseEventRequest
    ) -> SupplyChainImpactReport:
        """Record an upstream release, breaking change, suspicious release, or compromise."""
        breaking = request.is_breaking or _is_major_bump(request.old_version, request.new_version)
        suspicious_count = len(request.suspicious_indicators)

        if request.is_compromised:
            signal_type = SignalType.COMPROMISED_PACKAGE
            severity = SeverityLevel.CRITICAL
            penalty = 1.0
            block = True
            material = True
            title = f"Compromised package release: {request.package_name}@{request.new_version}"
            block_reason = f"Compromised package {request.package_name}@{request.new_version}"
        elif suspicious_count > 0:
            signal_type = SignalType.SUSPICIOUS_RELEASE
            block = suspicious_count >= 2
            severity = SeverityLevel.CRITICAL if block else SeverityLevel.HIGH
            penalty = 0.50 if block else 0.35
            material = True
            title = f"Suspicious release detected: {request.package_name}@{request.new_version}"
            block_reason = (
                f"Multiple suspicious release indicators on "
                f"{request.package_name}@{request.new_version}"
                if block
                else ""
            )
        elif breaking:
            signal_type = SignalType.BREAKING_CHANGE
            severity = SeverityLevel.HIGH
            penalty = 0.20
            block = False
            material = True
            title = (
                f"Breaking upstream release: {request.package_name} "
                f"{request.old_version} -> {request.new_version}"
            )
            block_reason = ""
        else:
            signal_type = SignalType.RELEASE
            severity = SeverityLevel.INFO
            penalty = 0.0
            block = False
            material = False
            title = f"Upstream release: {request.package_name}@{request.new_version}"
            block_reason = ""

        signal = SupplyChainSignal(
            signal_id=f"sig-{uuid.uuid4().hex[:12]}",
            signal_type=signal_type,
            package_name=request.package_name,
            ecosystem=request.ecosystem.lower(),
            severity=severity,
            title=title,
            summary=request.summary,
            old_version=request.old_version,
            new_version=request.new_version,
            suspicious_indicators=list(request.suspicious_indicators),
            source_evidence=request.source_evidence,
            material=material,
        )
        affected = self._find_affected_capabilities(request.package_name, request.ecosystem)
        return self._apply_signal_to_capabilities(
            signal=signal,
            capabilities=affected,
            penalty=penalty,
            block_capability=block,
            trigger_review=material,
            block_reason=block_reason,
        )

    def record_maintainer_activity(
        self, request: RecordMaintainerActivityRequest
    ) -> tuple[DependencyHealthScore, SupplyChainImpactReport | None]:
        """Record maintainer telemetry, score dependency health, and flag abandonment."""
        eco = request.ecosystem.lower()
        key = (request.package_name.lower(), eco)
        profile = MaintainerProfile(
            package_name=request.package_name,
            ecosystem=eco,
            active_maintainers=request.active_maintainers,
            commits_last_90d=request.commits_last_90d,
            days_since_last_release=request.days_since_last_release,
            days_since_last_commit=request.days_since_last_commit,
            archived=request.archived,
            bus_factor=request.bus_factor,
            recent_maintainer_turnover=request.recent_maintainer_turnover,
        )
        self._maintainer_profiles[key] = profile
        health = self.get_dependency_health(request.package_name, ecosystem=eco)

        affected = self._find_affected_capabilities(request.package_name, eco)
        if health.abandoned:
            signal = SupplyChainSignal(
                signal_id=f"sig-{uuid.uuid4().hex[:12]}",
                signal_type=SignalType.ABANDONED_PROJECT,
                package_name=request.package_name,
                ecosystem=eco,
                severity=SeverityLevel.HIGH,
                title=f"Abandoned upstream project: {request.package_name}",
                summary="; ".join(health.reasons),
                source_evidence=request.source_evidence,
                material=True,
            )
            report = self._apply_signal_to_capabilities(
                signal=signal,
                capabilities=affected,
                penalty=0.25,
                block_capability=False,
                trigger_review=True,
            )
            return health, report

        if health.bus_factor_risk or health.stale_release or profile.recent_maintainer_turnover:
            signal = SupplyChainSignal(
                signal_id=f"sig-{uuid.uuid4().hex[:12]}",
                signal_type=SignalType.MAINTAINER_ACTIVITY,
                package_name=request.package_name,
                ecosystem=eco,
                severity=SeverityLevel.MEDIUM,
                title=f"Degraded maintainer health: {request.package_name}",
                summary="; ".join(health.reasons),
                source_evidence=request.source_evidence,
                material=True,
            )
            report = self._apply_signal_to_capabilities(
                signal=signal,
                capabilities=affected,
                penalty=0.12,
                block_capability=False,
                trigger_review=True,
            )
            return health, report

        return health, None

    def get_dependency_health(
        self, package_name: str, *, ecosystem: str = "pypi"
    ) -> DependencyHealthScore:
        """Compute dependency health score from maintainer telemetry and active vulns."""
        eco = ecosystem.lower()
        key = (package_name.lower(), eco)
        profile = self._maintainer_profiles.get(key)
        active_vulns = sum(
            1
            for sig in self._signals.values()
            if sig.signal_type == SignalType.VULNERABILITY
            and sig.package_name.lower() == package_name.lower()
            and sig.ecosystem == eco
        )

        score = 1.0
        reasons: list[str] = []
        abandoned = False
        bus_factor_risk = False
        stale_release = False

        if profile is not None:
            if profile.archived:
                abandoned = True
                score -= 0.60
                reasons.append("Upstream repository is archived")
            elif profile.days_since_last_commit >= 365 and profile.days_since_last_release >= 365:
                abandoned = True
                score -= 0.50
                reasons.append("No commits or releases in 365+ days")

            if profile.active_maintainers <= 1 or profile.bus_factor <= 1:
                bus_factor_risk = True
                score -= 0.15
                reasons.append("Single-maintainer bus factor risk")

            if profile.recent_maintainer_turnover:
                score -= 0.20
                reasons.append("Recent maintainer ownership turnover")

            if profile.days_since_last_release >= 270 and not abandoned:
                stale_release = True
                score -= 0.15
                reasons.append("Release cadence stale (270+ days)")

            if profile.commits_last_90d == 0 and not abandoned:
                score -= 0.10
                reasons.append("Zero commits in last 90 days")

        if active_vulns > 0:
            score -= min(0.45, 0.15 * active_vulns)
            reasons.append(f"{active_vulns} active vulnerability signal(s)")

        return DependencyHealthScore(
            package_name=package_name,
            ecosystem=eco,
            health_score=_clamp_confidence(score),
            abandoned=abandoned,
            bus_factor_risk=bus_factor_risk,
            stale_release=stale_release,
            active_vulnerabilities=active_vulns,
            reasons=reasons,
        )

    # ------------------------------------------------------------------
    # Reviews, signals & summary
    # ------------------------------------------------------------------
    def list_signals(
        self,
        *,
        package_name: str | None = None,
        signal_type: SignalType | None = None,
    ) -> list[SupplyChainSignal]:
        """List recorded supply-chain signals with optional filters."""
        signals = list(self._signals.values())
        if package_name:
            target = package_name.lower()
            signals = [s for s in signals if s.package_name.lower() == target]
        if signal_type is not None:
            signals = [s for s in signals if s.signal_type == signal_type]
        return signals

    def list_reviews(
        self,
        *,
        capability_id: str | None = None,
        review_status: ReviewStatus | None = None,
    ) -> list[ReviewTrigger]:
        """List triggered catalog reviews with optional filters."""
        reviews = list(self._reviews.values())
        if capability_id:
            reviews = [r for r in reviews if r.capability_id == capability_id]
        if review_status is not None:
            reviews = [r for r in reviews if r.review_status == review_status]
        return reviews

    def resolve_review(
        self, review_id: str, request: ResolveReviewRequest
    ) -> ReviewTrigger:
        """Resolve or dismiss an open review trigger."""
        review = self._reviews.get(review_id)
        if review is None:
            raise SupplyChainNotFoundError(f"Review '{review_id}' not found.")
        if request.resolution not in {ReviewStatus.RESOLVED, ReviewStatus.DISMISSED}:
            raise SupplyChainValidationError(
                "Resolution status must be 'resolved' or 'dismissed'."
            )

        now = datetime.now(UTC)
        review.review_status = request.resolution
        review.reviewer = request.reviewer
        review.resolution_note = request.resolution_note
        review.updated_at = now

        cap = self._capabilities.get(review.capability_id)
        if cap is not None:
            cap.open_review_ids = [rid for rid in cap.open_review_ids if rid != review_id]
            if not cap.open_review_ids:
                if request.restore_confidence:
                    cap.current_confidence = cap.base_confidence
                    cap.blocked_reasons = []
                    cap.status = CatalogStatus.HEALTHY
                elif cap.status == CatalogStatus.REVIEW_REQUIRED:
                    cap.status = (
                        CatalogStatus.HEALTHY
                        if cap.current_confidence >= 0.75
                        else CatalogStatus.DEGRADED
                    )
            cap.updated_at = now
        return review

    def get_summary(self) -> dict[str, Any]:
        """Return aggregate supply-chain posture metrics across the catalog."""
        caps = list(self._capabilities.values())
        open_reviews = [r for r in self._reviews.values() if r.review_status == ReviewStatus.OPEN]
        return {
            "total_capabilities": len(caps),
            "healthy_capabilities": sum(1 for c in caps if c.status == CatalogStatus.HEALTHY),
            "degraded_capabilities": sum(1 for c in caps if c.status == CatalogStatus.DEGRADED),
            "review_required_capabilities": sum(
                1 for c in caps if c.status == CatalogStatus.REVIEW_REQUIRED
            ),
            "blocked_capabilities": sum(1 for c in caps if c.status == CatalogStatus.BLOCKED),
            "total_signals": len(self._signals),
            "material_signals": sum(1 for s in self._signals.values() if s.material),
            "open_reviews": len(open_reviews),
            "sbom_covered_capabilities": sum(1 for c in caps if bool(c.latest_sbom_id)),
            "verified_provenance_capabilities": sum(
                1
                for c in caps
                if c.provenance is not None and c.provenance.status == AttestationStatus.VERIFIED
            ),
            "reproducible_build_capabilities": sum(
                1
                for c in caps
                if c.reproducible_build is not None
                and c.reproducible_build.verified_reproducible
            ),
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _find_affected_capabilities(
        self, package_name: str, ecosystem: str
    ) -> list[TrackedCapability]:
        target_pkg = package_name.strip().lower()
        target_eco = ecosystem.strip().lower()
        affected: list[TrackedCapability] = []
        for cap in self._capabilities.values():
            if cap.name.lower() == target_pkg and cap.ecosystem == target_eco:
                affected.append(cap)
                continue
            if any(
                dep.name.lower() == target_pkg and dep.ecosystem.lower() == target_eco
                for dep in cap.dependencies
            ):
                affected.append(cap)
        return affected

    def _apply_signal_to_capabilities(
        self,
        *,
        signal: SupplyChainSignal,
        capabilities: list[TrackedCapability],
        penalty: float,
        block_capability: bool,
        trigger_review: bool,
        block_reason: str = "",
    ) -> SupplyChainImpactReport:
        self._signals[signal.signal_id] = signal
        affected_ids: list[str] = []
        blocked_ids: list[str] = []
        review_ids: list[str] = []
        confidence_deltas: dict[str, float] = {}
        now = datetime.now(UTC)

        for cap in capabilities:
            affected_ids.append(cap.capability_id)
            conf_before = cap.current_confidence
            status_before = cap.status

            conf_after = _clamp_confidence(conf_before - penalty)
            cap.current_confidence = conf_after
            confidence_deltas[cap.capability_id] = round(conf_after - conf_before, 4)

            if signal.signal_id not in cap.active_signal_ids:
                cap.active_signal_ids.append(signal.signal_id)

            if block_capability:
                cap.status = CatalogStatus.BLOCKED
                blocked_ids.append(cap.capability_id)
                reason_text = block_reason or signal.title
                if reason_text not in cap.blocked_reasons:
                    cap.blocked_reasons.append(reason_text)
            elif trigger_review:
                cap.status = _merge_status(cap.status, CatalogStatus.REVIEW_REQUIRED)
            elif penalty > 0.0:
                cap.status = _merge_status(cap.status, CatalogStatus.DEGRADED)

            if trigger_review:
                review = ReviewTrigger(
                    review_id=f"rev-{uuid.uuid4().hex[:12]}",
                    capability_id=cap.capability_id,
                    trigger_signal_ids=[signal.signal_id],
                    reason=signal.title,
                    severity=signal.severity,
                    confidence_before=conf_before,
                    confidence_after=conf_after,
                    status_before=status_before,
                    status_after=cap.status,
                )
                self._reviews[review.review_id] = review
                cap.open_review_ids.append(review.review_id)
                review_ids.append(review.review_id)

            cap.updated_at = now

        return SupplyChainImpactReport(
            signal=signal,
            affected_capability_ids=affected_ids,
            blocked_capability_ids=blocked_ids,
            review_ids=review_ids,
            confidence_deltas=confidence_deltas,
        )
