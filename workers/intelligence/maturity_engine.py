"""P2-06 — Capability maturity and promotion engine.

Makes capability maturity levels (L0-L5) strictly reflect verifiable, fresh,
independent evidence with:
- Explicit maturity rubric (L0-L5)
- Evidence weighting with documentation caps and staleness decay
- Independent test requirements for verified levels (L3+)
- Tamper-evident promotion/demotion audit history
- Deprecation and supersession lifecycle handling
- Confidence calibration
- Adversarial defenses against fabricated and circular evidence
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from workers.intelligence.quality_scoring import BLOCKED_LICENSES, PERMISSIVE_LICENSES

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")
_PLACEHOLDER_REFS = frozenset(
    {"", "none", "null", "n/a", "na", "todo", "tbd", "fake", "mock", "placeholder", "dummy"}
)
_FUTURE_SKEW_TOLERANCE = timedelta(minutes=5)


class MaturityLevel(StrEnum):
    """Canonical ENVIOR capability maturity levels."""

    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"
    L4 = "L4"
    L5 = "L5"

    @property
    def rank(self) -> int:
        return int(self.value[1:])

    @property
    def is_verified(self) -> bool:
        return self.rank >= 3


class LifecycleStatus(StrEnum):
    """Lifecycle status of a capability record."""

    ACTIVE = "active"
    DEPRECATED = "deprecated"
    SUPERSEDED = "superseded"
    REVOKED = "revoked"


class EvidenceType(StrEnum):
    """Supported evidence categories for capability maturity evaluation."""

    DOCUMENTATION = "documentation"
    STATIC_ANALYSIS = "static_analysis"
    SELF_TEST = "self_test"
    INDEPENDENT_TEST = "independent_test"
    INTEGRATION_TEST = "integration_test"
    SECURITY_SCAN = "security_scan"
    BENCHMARK = "benchmark"
    PRODUCTION_TELEMETRY = "production_telemetry"


EVIDENCE_WEIGHTS: dict[EvidenceType, float] = {
    EvidenceType.DOCUMENTATION: 0.10,
    EvidenceType.STATIC_ANALYSIS: 0.15,
    EvidenceType.SELF_TEST: 0.15,
    EvidenceType.INDEPENDENT_TEST: 0.35,
    EvidenceType.INTEGRATION_TEST: 0.25,
    EvidenceType.SECURITY_SCAN: 0.25,
    EvidenceType.BENCHMARK: 0.20,
    EvidenceType.PRODUCTION_TELEMETRY: 0.25,
}

# Maximum score contribution per evidence type so repeated docs or single-category
# submissions cannot inflate a capability into verified maturity.
EVIDENCE_TYPE_CAPS: dict[EvidenceType, float] = {
    EvidenceType.DOCUMENTATION: 0.15,
    EvidenceType.STATIC_ANALYSIS: 0.20,
    EvidenceType.SELF_TEST: 0.20,
    EvidenceType.INDEPENDENT_TEST: 0.40,
    EvidenceType.INTEGRATION_TEST: 0.30,
    EvidenceType.SECURITY_SCAN: 0.30,
    EvidenceType.BENCHMARK: 0.25,
    EvidenceType.PRODUCTION_TELEMETRY: 0.30,
}

DEFAULT_EVIDENCE_TTL_DAYS: dict[EvidenceType, int] = {
    EvidenceType.DOCUMENTATION: 180,
    EvidenceType.STATIC_ANALYSIS: 90,
    EvidenceType.SELF_TEST: 60,
    EvidenceType.INDEPENDENT_TEST: 90,
    EvidenceType.INTEGRATION_TEST: 60,
    EvidenceType.SECURITY_SCAN: 60,
    EvidenceType.BENCHMARK: 90,
    EvidenceType.PRODUCTION_TELEMETRY: 30,
}


class MaturityRubricEntry(BaseModel):
    """Explicit criteria required to qualify for a maturity level."""

    model_config = ConfigDict(frozen=True)

    level: MaturityLevel
    title: str
    description: str
    verified: bool
    min_weighted_score: float = Field(ge=0.0, le=1.0)
    requires_permissive_license: bool = False
    requires_zero_critical_findings: bool = False
    requires_independent_tests: bool = False
    requires_security_scan: bool = False
    requires_integration_tests: bool = False
    requires_benchmark_or_production: bool = False
    requires_approval: bool = False
    min_distinct_evidence_types: int = Field(default=0, ge=0)


MATURITY_RUBRIC: dict[MaturityLevel, MaturityRubricEntry] = {
    MaturityLevel.L0: MaturityRubricEntry(
        level=MaturityLevel.L0,
        title="Unverified / Blocked",
        description="Discovered capability lacking usable evidence, or blocked by license/security.",
        verified=False,
        min_weighted_score=0.0,
    ),
    MaturityLevel.L1: MaturityRubricEntry(
        level=MaturityLevel.L1,
        title="Documented",
        description="Has documentation or static analysis with valid provenance, but no passing tests.",
        verified=False,
        min_weighted_score=0.06,
        requires_zero_critical_findings=True,
        min_distinct_evidence_types=1,
    ),
    MaturityLevel.L2: MaturityRubricEntry(
        level=MaturityLevel.L2,
        title="Analyzed",
        description="Permissive license with static/self-test evidence, not yet independently verified.",
        verified=False,
        min_weighted_score=0.30,
        requires_permissive_license=True,
        requires_zero_critical_findings=True,
        min_distinct_evidence_types=2,
    ),
    MaturityLevel.L3: MaturityRubricEntry(
        level=MaturityLevel.L3,
        title="Verified",
        description="Independently tested and security-scanned with permissive license and fresh evidence.",
        verified=True,
        min_weighted_score=0.55,
        requires_permissive_license=True,
        requires_zero_critical_findings=True,
        requires_independent_tests=True,
        requires_security_scan=True,
        min_distinct_evidence_types=2,
    ),
    MaturityLevel.L4: MaturityRubricEntry(
        level=MaturityLevel.L4,
        title="Hardened",
        description="Verified capability with independent integration tests, security scan, and docs.",
        verified=True,
        min_weighted_score=0.75,
        requires_permissive_license=True,
        requires_zero_critical_findings=True,
        requires_independent_tests=True,
        requires_security_scan=True,
        requires_integration_tests=True,
        min_distinct_evidence_types=3,
    ),
    MaturityLevel.L5: MaturityRubricEntry(
        level=MaturityLevel.L5,
        title="Production Proven",
        description="Hardened capability with independent benchmark or production telemetry and approval.",
        verified=True,
        min_weighted_score=0.88,
        requires_permissive_license=True,
        requires_zero_critical_findings=True,
        requires_independent_tests=True,
        requires_security_scan=True,
        requires_integration_tests=True,
        requires_benchmark_or_production=True,
        requires_approval=True,
        min_distinct_evidence_types=4,
    ),
}


class EvidenceRecord(BaseModel):
    """Single piece of structured evidence submitted for a capability."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    evidence_type: EvidenceType
    passed: bool
    independent: bool = False
    producer: str = Field(min_length=1, max_length=128)
    artifact_ref: str = Field(default="", max_length=512)
    artifact_sha256: str = Field(default="", max_length=64)
    commit_sha: str = Field(default="", max_length=64)
    collected_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ttl_days: int | None = Field(default=None, ge=1, le=730)
    derived_from_ids: list[str] = Field(default_factory=list)
    critical_findings: int = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=1000)

    @field_validator("collected_at")
    @classmethod
    def _ensure_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class IntegrityViolation(BaseModel):
    """Detected fabricated, circular, replayed, or otherwise invalid evidence."""

    evidence_id: str
    kind: str
    detail: str


class ConfidenceCalibration(BaseModel):
    """Calibrated confidence score and breakdown."""

    raw_score: float = Field(ge=0.0, le=1.0)
    calibrated_confidence: float = Field(ge=0.0, le=1.0)
    staleness_penalty: float = Field(ge=0.0, le=1.0)
    integrity_penalty: float = Field(ge=0.0, le=1.0)
    failure_penalty: float = Field(ge=0.0, le=1.0)
    diversity_factor: float = Field(ge=0.0, le=1.0)
    band: str
    explanation: str


class MaturityTransitionEvent(BaseModel):
    """Immutable, hash-chained audit event for maturity and lifecycle changes."""

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    capability_id: str
    action: str
    from_maturity: MaturityLevel
    to_maturity: MaturityLevel
    from_status: LifecycleStatus
    to_status: LifecycleStatus
    actor: str
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)
    calibrated_confidence: float = Field(ge=0.0, le=1.0)
    previous_event_hash: str = ""
    event_hash: str = ""


class EvaluationResult(BaseModel):
    """Full transparent result of evaluating a capability's maturity."""

    capability_id: str
    previous_maturity: MaturityLevel
    evaluated_maturity: MaturityLevel
    lifecycle_status: LifecycleStatus
    eligible_for_reuse: bool
    weighted_score: float = Field(ge=0.0, le=1.0)
    confidence: ConfidenceCalibration
    valid_evidence_ids: list[str] = Field(default_factory=list)
    stale_evidence_ids: list[str] = Field(default_factory=list)
    failed_evidence_ids: list[str] = Field(default_factory=list)
    integrity_violations: list[IntegrityViolation] = Field(default_factory=list)
    blockers_by_level: dict[str, list[str]] = Field(default_factory=dict)
    transition_recorded: bool = False


class PromotionDecision(BaseModel):
    """Result of an explicit promotion request to a target maturity level."""

    capability_id: str
    requested_maturity: MaturityLevel
    granted: bool
    resulting_maturity: MaturityLevel
    blockers: list[str] = Field(default_factory=list)
    evaluation: EvaluationResult


class CapabilityMaturityState(BaseModel):
    """Tracked state for a capability in the maturity and promotion engine."""

    capability_id: str
    name: str
    version: str
    author: str = "unknown"
    source_commit: str
    license: str
    maturity: MaturityLevel = MaturityLevel.L0
    status: LifecycleStatus = LifecycleStatus.ACTIVE
    calibrated_confidence: float = 0.0
    approved_by: str | None = None
    evidence: list[EvidenceRecord] = Field(default_factory=list)
    history: list[MaturityTransitionEvent] = Field(default_factory=list)
    deprecated_reason: str | None = None
    deprecated_at: datetime | None = None
    superseded_by: str | None = None
    supersedes: list[str] = Field(default_factory=list)
    last_evaluated_at: datetime | None = None


def _utcnow(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    return now.replace(tzinfo=UTC) if now.tzinfo is None else now.astimezone(UTC)


def _compute_event_hash(event: MaturityTransitionEvent) -> str:
    payload = {
        "event_id": event.event_id,
        "timestamp": event.timestamp.isoformat(),
        "capability_id": event.capability_id,
        "action": event.action,
        "from_maturity": event.from_maturity.value,
        "to_maturity": event.to_maturity.value,
        "from_status": event.from_status.value,
        "to_status": event.to_status.value,
        "actor": event.actor,
        "reason": event.reason,
        "evidence_ids": event.evidence_ids,
        "calibrated_confidence": event.calibrated_confidence,
        "previous_event_hash": event.previous_event_hash,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _is_valid_sha256(digest: str) -> bool:
    cleaned = digest.strip().lower()
    if not _SHA256_RE.match(cleaned):
        return False
    # Reject trivial fabricated digests (e.g. all zeros, all 'a', or <= 2 unique hex chars).
    return len(set(cleaned)) > 2


def _detect_circular_evidence(evidence: list[EvidenceRecord]) -> set[str]:
    """Return IDs of all evidence records participating in a cycle or self-loop."""
    graph: dict[str, list[str]] = {e.evidence_id: list(e.derived_from_ids) for e in evidence}
    cyclic: set[str] = set()

    for start_id in graph:
        # Check self-loop immediately.
        if start_id in graph[start_id]:
            cyclic.add(start_id)
            continue

        visited: set[str] = set()
        stack: list[tuple[str, list[str]]] = [(start_id, [start_id])]
        while stack:
            node, path = stack.pop()
            for nxt in graph.get(node, []):
                if nxt == start_id:
                    cyclic.update(path)
                elif nxt in graph and nxt not in visited:
                    visited.add(nxt)
                    stack.append((nxt, [*path, nxt]))

    return cyclic


def _normalize_producer(value: str) -> str:
    return value.strip().lower()


def _is_self_attested(record: EvidenceRecord, state: CapabilityMaturityState) -> bool:
    prod = _normalize_producer(record.producer)
    self_identities = {
        "self",
        "author",
        _normalize_producer(state.capability_id),
        _normalize_producer(state.name),
    }
    if state.author and _normalize_producer(state.author) != "unknown":
        self_identities.add(_normalize_producer(state.author))
    return prod in self_identities


def _confidence_band(score: float) -> str:
    if score >= 0.85:
        return "very_high"
    if score >= 0.65:
        return "high"
    if score >= 0.40:
        return "moderate"
    return "low"


class CapabilityMaturityEngine:
    """Evidence-driven capability maturity, promotion, demotion, and lifecycle engine."""

    def __init__(self) -> None:
        self._states: dict[str, CapabilityMaturityState] = {}

    def register(
        self,
        *,
        capability_id: str,
        name: str,
        version: str = "1.0.0",
        source_commit: str,
        license: str,
        author: str = "unknown",
        initial_evidence: list[EvidenceRecord] | None = None,
        now: datetime | None = None,
        actor: str = "system",
    ) -> CapabilityMaturityState:
        """Register a capability in the engine and run an initial evidence evaluation."""
        if capability_id in self._states:
            raise ValueError(f"Capability '{capability_id}' is already registered.")
        if not _COMMIT_SHA_RE.match(source_commit.strip()):
            raise ValueError(f"Invalid source_commit '{source_commit}': must be 7-40 hex chars.")

        state = CapabilityMaturityState(
            capability_id=capability_id,
            name=name,
            version=version,
            author=author,
            source_commit=source_commit.strip(),
            license=license,
            evidence=list(initial_evidence or []),
        )
        self._states[capability_id] = state
        self.evaluate(capability_id, now=now, actor=actor, reason="initial_registration")
        return self._states[capability_id]

    def get_state(self, capability_id: str) -> CapabilityMaturityState:
        if capability_id not in self._states:
            raise KeyError(f"Unknown capability '{capability_id}'.")
        return self._states[capability_id]

    def add_evidence(
        self,
        capability_id: str,
        evidence: EvidenceRecord | list[EvidenceRecord],
        *,
        now: datetime | None = None,
        actor: str = "system",
        approved_by: str | None = None,
        reason: str = "evidence_added",
    ) -> EvaluationResult:
        """Append evidence to a capability and immediately re-evaluate maturity."""
        state = self.get_state(capability_id)
        items = [evidence] if isinstance(evidence, EvidenceRecord) else list(evidence)
        existing_ids = {e.evidence_id for e in state.evidence}
        for item in items:
            if item.evidence_id in existing_ids:
                raise ValueError(f"Duplicate evidence_id '{item.evidence_id}'.")
            state.evidence.append(item)
            existing_ids.add(item.evidence_id)
        return self.evaluate(
            capability_id,
            now=now,
            actor=actor,
            approved_by=approved_by,
            reason=reason,
        )

    def evaluate(
        self,
        capability_id: str,
        *,
        now: datetime | None = None,
        actor: str = "system",
        approved_by: str | None = None,
        reason: str = "evidence_evaluation",
    ) -> EvaluationResult:
        """Evaluate all evidence, update maturity (promote or demote), and record audit history."""
        state = self.get_state(capability_id)
        eval_time = _utcnow(now)
        if approved_by:
            state.approved_by = approved_by

        prev_maturity = state.maturity
        prev_status = state.status

        # 1. Integrity & anti-adversarial checks (fabricated, circular, replayed, self-attested).
        violations: list[IntegrityViolation] = []
        invalid_ids: set[str] = set()
        evidence_by_id = {e.evidence_id: e for e in state.evidence}

        cyclic_ids = _detect_circular_evidence(state.evidence)
        for cid in sorted(cyclic_ids):
            invalid_ids.add(cid)
            violations.append(
                IntegrityViolation(
                    evidence_id=cid,
                    kind="circular_evidence",
                    detail="Evidence participates in a self-referential or circular dependency chain.",
                )
            )

        seen_hashes: dict[str, str] = {}
        for ev in state.evidence:
            if ev.evidence_id in invalid_ids:
                continue

            if ev.collected_at > eval_time + _FUTURE_SKEW_TOLERANCE:
                invalid_ids.add(ev.evidence_id)
                violations.append(
                    IntegrityViolation(
                        evidence_id=ev.evidence_id,
                        kind="fabricated_timestamp",
                        detail="Evidence timestamp is in the future.",
                    )
                )
                continue

            if ev.artifact_ref.strip().lower() in _PLACEHOLDER_REFS:
                invalid_ids.add(ev.evidence_id)
                violations.append(
                    IntegrityViolation(
                        evidence_id=ev.evidence_id,
                        kind="fabricated_artifact_ref",
                        detail="Evidence artifact_ref is missing or a placeholder value.",
                    )
                )
                continue

            if not _is_valid_sha256(ev.artifact_sha256):
                invalid_ids.add(ev.evidence_id)
                violations.append(
                    IntegrityViolation(
                        evidence_id=ev.evidence_id,
                        kind="fabricated_digest",
                        detail="Evidence artifact_sha256 is missing, malformed, or a trivial placeholder.",
                    )
                )
                continue

            digest_key = ev.artifact_sha256.strip().lower()
            if digest_key in seen_hashes:
                invalid_ids.add(ev.evidence_id)
                violations.append(
                    IntegrityViolation(
                        evidence_id=ev.evidence_id,
                        kind="replayed_evidence",
                        detail=f"Artifact SHA-256 duplicates existing evidence '{seen_hashes[digest_key]}'.",
                    )
                )
                continue
            seen_hashes[digest_key] = ev.evidence_id

            if ev.independent and _is_self_attested(ev, state):
                invalid_ids.add(ev.evidence_id)
                violations.append(
                    IntegrityViolation(
                        evidence_id=ev.evidence_id,
                        kind="circular_self_attestation",
                        detail=(
                            f"Producer '{ev.producer}' cannot attest independent evidence "
                            f"for capability '{state.name}'."
                        ),
                    )
                )
                continue

            # Check lineage references exist and are not themselves invalid or failed.
            for parent_id in ev.derived_from_ids:
                parent = evidence_by_id.get(parent_id)
                if parent is None:
                    invalid_ids.add(ev.evidence_id)
                    violations.append(
                        IntegrityViolation(
                            evidence_id=ev.evidence_id,
                            kind="dangling_lineage",
                            detail=f"Derived from unknown evidence '{parent_id}'.",
                        )
                    )
                    break
                if parent_id in invalid_ids or not parent.passed:
                    invalid_ids.add(ev.evidence_id)
                    violations.append(
                        IntegrityViolation(
                            evidence_id=ev.evidence_id,
                            kind="tainted_lineage",
                            detail=f"Derived from invalid or failed evidence '{parent_id}'.",
                        )
                    )
                    break

        # 2. Classify remaining evidence into fresh-valid, stale, and failed.
        valid_evidence: list[EvidenceRecord] = []
        stale_evidence: list[EvidenceRecord] = []
        failed_evidence: list[EvidenceRecord] = []
        fresh_critical_findings = 0

        for ev in state.evidence:
            if ev.evidence_id in invalid_ids:
                continue

            # Evidence for a different commit is treated as stale for the current version.
            if ev.commit_sha.strip() and ev.commit_sha.strip() != state.source_commit:
                stale_evidence.append(ev)
                continue

            ttl = ev.ttl_days or DEFAULT_EVIDENCE_TTL_DAYS[ev.evidence_type]
            age = eval_time - ev.collected_at
            if age > timedelta(days=ttl):
                stale_evidence.append(ev)
                continue

            if not ev.passed:
                failed_evidence.append(ev)
                if ev.critical_findings > 0:
                    fresh_critical_findings += ev.critical_findings
                continue

            if ev.critical_findings > 0:
                failed_evidence.append(ev)
                fresh_critical_findings += ev.critical_findings
                continue

            valid_evidence.append(ev)

        # 3. Compute weighted evidence score with per-type caps and age decay.
        contribution_by_type: dict[EvidenceType, float] = {}
        age_ratios: list[float] = []

        for ev in valid_evidence:
            ttl = ev.ttl_days or DEFAULT_EVIDENCE_TTL_DAYS[ev.evidence_type]
            age_days = max(0.0, (eval_time - ev.collected_at).total_seconds() / 86400.0)
            age_ratio = min(1.0, age_days / float(ttl))
            age_ratios.append(age_ratio)

            # Linear freshness decay down to 60% of weight near TTL expiry.
            freshness_factor = 1.0 - 0.4 * age_ratio
            base_weight = EVIDENCE_WEIGHTS[ev.evidence_type]
            if ev.independent and ev.evidence_type in {
                EvidenceType.INDEPENDENT_TEST,
                EvidenceType.INTEGRATION_TEST,
                EvidenceType.SECURITY_SCAN,
                EvidenceType.BENCHMARK,
                EvidenceType.PRODUCTION_TELEMETRY,
            }:
                base_weight *= 1.0
            else:
                # Non-independent execution of verifying types is discounted.
                if ev.evidence_type in {
                    EvidenceType.INDEPENDENT_TEST,
                    EvidenceType.INTEGRATION_TEST,
                    EvidenceType.BENCHMARK,
                }:
                    base_weight *= 0.4

            current = contribution_by_type.get(ev.evidence_type, 0.0)
            cap = EVIDENCE_TYPE_CAPS[ev.evidence_type]
            contribution_by_type[ev.evidence_type] = min(
                cap, current + base_weight * freshness_factor
            )

        raw_weighted_score = min(1.0, sum(contribution_by_type.values()))

        # Failed fresh evidence actively penalizes the score.
        failure_penalty = min(0.50, 0.20 * len(failed_evidence))
        weighted_score = round(max(0.0, raw_weighted_score - failure_penalty), 4)

        # 4. Evaluate rubric gates for each maturity level L0 -> L5.
        has_permissive_license = state.license in PERMISSIVE_LICENSES
        has_blocked_license = state.license in BLOCKED_LICENSES

        has_independent_test = any(
            ev.independent
            and ev.evidence_type in {EvidenceType.INDEPENDENT_TEST, EvidenceType.INTEGRATION_TEST}
            for ev in valid_evidence
        )
        has_failed_independent_test = any(
            ev.evidence_type in {EvidenceType.INDEPENDENT_TEST, EvidenceType.INTEGRATION_TEST}
            for ev in failed_evidence
        )
        has_security_scan = any(
            ev.evidence_type == EvidenceType.SECURITY_SCAN and ev.critical_findings == 0
            for ev in valid_evidence
        )
        has_failed_security_scan = any(
            ev.evidence_type == EvidenceType.SECURITY_SCAN for ev in failed_evidence
        )
        has_integration_test = any(
            ev.independent and ev.evidence_type == EvidenceType.INTEGRATION_TEST
            for ev in valid_evidence
        )
        has_benchmark_or_prod = any(
            ev.independent
            and ev.evidence_type in {EvidenceType.BENCHMARK, EvidenceType.PRODUCTION_TELEMETRY}
            for ev in valid_evidence
        )
        distinct_types = {ev.evidence_type for ev in valid_evidence}
        only_documentation = bool(distinct_types) and distinct_types == {EvidenceType.DOCUMENTATION}

        blockers_by_level: dict[str, list[str]] = {}
        qualified_level = MaturityLevel.L0

        for level in (
            MaturityLevel.L1,
            MaturityLevel.L2,
            MaturityLevel.L3,
            MaturityLevel.L4,
            MaturityLevel.L5,
        ):
            entry = MATURITY_RUBRIC[level]
            blockers: list[str] = []

            if has_blocked_license:
                blockers.append(f"Blocked license '{state.license}' is not eligible.")
            if entry.requires_permissive_license and not has_permissive_license:
                blockers.append(
                    f"License '{state.license}' is not in approved permissive licenses."
                )
            if entry.requires_zero_critical_findings and fresh_critical_findings > 0:
                blockers.append(
                    f"{fresh_critical_findings} unresolved critical security finding(s)."
                )
            if entry.verified and only_documentation:
                blockers.append("A capability cannot become verified from documentation alone.")
            if entry.requires_independent_tests and not has_independent_test:
                blockers.append("Fresh passing independent test evidence is required.")
            if entry.verified and has_failed_independent_test:
                blockers.append("Recent independent test failure blocks verified maturity.")
            if entry.requires_security_scan and not has_security_scan:
                blockers.append("Fresh passing security scan evidence is required.")
            if entry.verified and has_failed_security_scan:
                blockers.append("Recent security scan failure blocks verified maturity.")
            if entry.requires_integration_tests and not has_integration_test:
                blockers.append("Fresh passing independent integration test evidence is required.")
            if entry.requires_benchmark_or_production and not has_benchmark_or_prod:
                blockers.append(
                    "Fresh passing independent benchmark or production telemetry evidence is required."
                )
            if entry.requires_approval and not state.approved_by:
                blockers.append("Explicit human/governance approval is required for L5.")
            if len(distinct_types) < entry.min_distinct_evidence_types:
                blockers.append(
                    f"Requires at least {entry.min_distinct_evidence_types} distinct valid evidence types "
                    f"(found {len(distinct_types)})."
                )
            if weighted_score < entry.min_weighted_score:
                blockers.append(
                    f"Weighted evidence score {weighted_score:.2f} is below minimum "
                    f"{entry.min_weighted_score:.2f}."
                )

            blockers_by_level[level.value] = blockers
            if not blockers:
                qualified_level = level

        # Deprecated / superseded / revoked capabilities cannot be promoted above their current level,
        # though they can still be demoted if evidence fails or goes stale.
        target_level = qualified_level
        if state.status == LifecycleStatus.REVOKED:
            target_level = MaturityLevel.L0
        elif (
            state.status in {LifecycleStatus.DEPRECATED, LifecycleStatus.SUPERSEDED}
            and target_level.rank > prev_maturity.rank
        ):
            target_level = prev_maturity

        # 5. Calibrate confidence conservatively.
        avg_age_ratio = sum(age_ratios) / len(age_ratios) if age_ratios else 1.0
        staleness_penalty = round(min(0.45, 0.25 * avg_age_ratio + (0.05 * len(stale_evidence))), 4)
        integrity_penalty = round(min(0.50, 0.15 * len(violations)), 4)
        diversity_factor = round(min(1.0, len(distinct_types) / 4.0), 4)

        # Conservative calibration: cap confidence by maturity ceiling so unverified items
        # cannot report overconfident scores.
        level_ceilings = {
            MaturityLevel.L0: 0.20,
            MaturityLevel.L1: 0.40,
            MaturityLevel.L2: 0.60,
            MaturityLevel.L3: 0.82,
            MaturityLevel.L4: 0.92,
            MaturityLevel.L5: 0.98,
        }
        pre_cal = max(
            0.0,
            raw_weighted_score * (0.65 + 0.35 * diversity_factor)
            - staleness_penalty * 0.5
            - integrity_penalty
            - failure_penalty,
        )
        calibrated = round(min(level_ceilings[target_level], max(0.0, pre_cal)), 4)
        band = _confidence_band(calibrated)

        confidence = ConfidenceCalibration(
            raw_score=round(raw_weighted_score, 4),
            calibrated_confidence=calibrated,
            staleness_penalty=staleness_penalty,
            integrity_penalty=integrity_penalty,
            failure_penalty=round(failure_penalty, 4),
            diversity_factor=diversity_factor,
            band=band,
            explanation=(
                f"Calibrated for {target_level.value} with {len(valid_evidence)} valid, "
                f"{len(stale_evidence)} stale, {len(failed_evidence)} failed, and "
                f"{len(violations)} integrity-violating evidence record(s)."
            ),
        )

        # 6. Persist state and record auditable transition event if maturity changed or initial eval.
        state.maturity = target_level
        state.calibrated_confidence = calibrated
        state.last_evaluated_at = eval_time

        transition_recorded = False
        if not state.history or target_level != prev_maturity:
            if not state.history:
                action = "evaluate"
            elif target_level.rank > prev_maturity.rank:
                action = "promote"
            else:
                action = "demote"
            self._append_event(
                state=state,
                action=action,
                from_maturity=prev_maturity,
                to_maturity=target_level,
                from_status=prev_status,
                to_status=state.status,
                actor=actor,
                reason=reason,
                evidence_ids=[ev.evidence_id for ev in valid_evidence],
                calibrated_confidence=calibrated,
                timestamp=eval_time,
            )
            transition_recorded = True

        eligible_for_reuse = (
            state.status == LifecycleStatus.ACTIVE
            and target_level.rank >= 2
            and not has_blocked_license
            and fresh_critical_findings == 0
        )

        return EvaluationResult(
            capability_id=capability_id,
            previous_maturity=prev_maturity,
            evaluated_maturity=target_level,
            lifecycle_status=state.status,
            eligible_for_reuse=eligible_for_reuse,
            weighted_score=weighted_score,
            confidence=confidence,
            valid_evidence_ids=[ev.evidence_id for ev in valid_evidence],
            stale_evidence_ids=[ev.evidence_id for ev in stale_evidence],
            failed_evidence_ids=[ev.evidence_id for ev in failed_evidence],
            integrity_violations=violations,
            blockers_by_level=blockers_by_level,
            transition_recorded=transition_recorded,
        )

    def request_promotion(
        self,
        capability_id: str,
        target_maturity: MaturityLevel,
        *,
        now: datetime | None = None,
        actor: str = "system",
        approved_by: str | None = None,
    ) -> PromotionDecision:
        """Explicitly request promotion to a target maturity level with audit trail."""
        state = self.get_state(capability_id)
        eval_time = _utcnow(now)

        if state.status != LifecycleStatus.ACTIVE:
            evaluation = self.evaluate(
                capability_id, now=eval_time, actor=actor, approved_by=approved_by
            )
            blockers = [f"Capability status is '{state.status.value}'; promotions are blocked."]
            self._append_event(
                state=state,
                action="reject_promotion",
                from_maturity=state.maturity,
                to_maturity=state.maturity,
                from_status=state.status,
                to_status=state.status,
                actor=actor,
                reason=f"Rejected promotion to {target_maturity.value}: {blockers[0]}",
                evidence_ids=evaluation.valid_evidence_ids,
                calibrated_confidence=state.calibrated_confidence,
                timestamp=eval_time,
            )
            return PromotionDecision(
                capability_id=capability_id,
                requested_maturity=target_maturity,
                granted=False,
                resulting_maturity=state.maturity,
                blockers=blockers,
                evaluation=evaluation,
            )

        evaluation = self.evaluate(
            capability_id,
            now=eval_time,
            actor=actor,
            approved_by=approved_by,
            reason=f"promotion_request:{target_maturity.value}",
        )
        granted = evaluation.evaluated_maturity.rank >= target_maturity.rank
        blockers = list(evaluation.blockers_by_level.get(target_maturity.value, []))

        if not granted:
            self._append_event(
                state=state,
                action="reject_promotion",
                from_maturity=state.maturity,
                to_maturity=state.maturity,
                from_status=state.status,
                to_status=state.status,
                actor=actor,
                reason=(
                    f"Rejected promotion to {target_maturity.value}: "
                    f"{'; '.join(blockers) or 'insufficient evidence'}"
                ),
                evidence_ids=evaluation.valid_evidence_ids,
                calibrated_confidence=state.calibrated_confidence,
                timestamp=eval_time,
            )

        return PromotionDecision(
            capability_id=capability_id,
            requested_maturity=target_maturity,
            granted=granted,
            resulting_maturity=state.maturity,
            blockers=blockers,
            evaluation=evaluation,
        )

    def deprecate(
        self,
        capability_id: str,
        *,
        reason: str,
        actor: str = "system",
        now: datetime | None = None,
    ) -> CapabilityMaturityState:
        """Mark a capability as deprecated while preserving all historical evidence."""
        if not reason.strip():
            raise ValueError("Deprecation reason must be non-empty.")
        state = self.get_state(capability_id)
        if state.status == LifecycleStatus.REVOKED:
            raise ValueError(f"Capability '{capability_id}' is already revoked.")

        ts = _utcnow(now)
        prev_status = state.status
        state.status = LifecycleStatus.DEPRECATED
        state.deprecated_reason = reason.strip()
        state.deprecated_at = ts
        self._append_event(
            state=state,
            action="deprecate",
            from_maturity=state.maturity,
            to_maturity=state.maturity,
            from_status=prev_status,
            to_status=state.status,
            actor=actor,
            reason=reason.strip(),
            evidence_ids=[e.evidence_id for e in state.evidence],
            calibrated_confidence=state.calibrated_confidence,
            timestamp=ts,
        )
        return state

    def supersede(
        self,
        capability_id: str,
        replacement_id: str,
        *,
        reason: str,
        actor: str = "system",
        now: datetime | None = None,
    ) -> CapabilityMaturityState:
        """Mark a capability as superseded by a replacement without erasing audit history."""
        if not reason.strip():
            raise ValueError("Supersession reason must be non-empty.")
        if capability_id == replacement_id:
            raise ValueError("A capability cannot supersede itself.")

        state = self.get_state(capability_id)
        # Prevent supersession cycles (e.g., A -> B -> A).
        cursor: str | None = replacement_id
        visited: set[str] = {capability_id}
        while cursor is not None:
            if cursor in visited:
                raise ValueError(
                    f"Supersession cycle detected involving '{capability_id}' and '{replacement_id}'."
                )
            visited.add(cursor)
            next_state = self._states.get(cursor)
            cursor = next_state.superseded_by if next_state else None

        replacement_state = self._states.get(replacement_id)
        if replacement_state is not None and replacement_state.status == LifecycleStatus.REVOKED:
            raise ValueError(f"Replacement capability '{replacement_id}' is revoked.")

        ts = _utcnow(now)
        prev_status = state.status
        state.status = LifecycleStatus.SUPERSEDED
        state.superseded_by = replacement_id
        state.deprecated_reason = reason.strip()
        state.deprecated_at = state.deprecated_at or ts

        if replacement_state is not None and capability_id not in replacement_state.supersedes:
            replacement_state.supersedes.append(capability_id)

        self._append_event(
            state=state,
            action="supersede",
            from_maturity=state.maturity,
            to_maturity=state.maturity,
            from_status=prev_status,
            to_status=state.status,
            actor=actor,
            reason=f"Superseded by {replacement_id}: {reason.strip()}",
            evidence_ids=[e.evidence_id for e in state.evidence],
            calibrated_confidence=state.calibrated_confidence,
            timestamp=ts,
        )
        return state

    def revoke(
        self,
        capability_id: str,
        *,
        reason: str,
        actor: str = "system",
        now: datetime | None = None,
    ) -> CapabilityMaturityState:
        """Revoke a capability from reuse and demote maturity to L0."""
        if not reason.strip():
            raise ValueError("Revocation reason must be non-empty.")
        state = self.get_state(capability_id)
        ts = _utcnow(now)
        prev_maturity = state.maturity
        prev_status = state.status
        state.status = LifecycleStatus.REVOKED
        state.maturity = MaturityLevel.L0
        state.calibrated_confidence = 0.0
        state.deprecated_reason = reason.strip()
        self._append_event(
            state=state,
            action="revoke",
            from_maturity=prev_maturity,
            to_maturity=MaturityLevel.L0,
            from_status=prev_status,
            to_status=LifecycleStatus.REVOKED,
            actor=actor,
            reason=reason.strip(),
            evidence_ids=[],
            calibrated_confidence=0.0,
            timestamp=ts,
        )
        return state

    def get_history(self, capability_id: str) -> list[MaturityTransitionEvent]:
        return list(self.get_state(capability_id).history)

    def verify_history_integrity(self, capability_id: str) -> bool:
        """Verify the hash chain of a capability's promotion/demotion history."""
        history = self.get_state(capability_id).history
        prev_hash = ""
        for event in history:
            if event.previous_event_hash != prev_hash:
                return False
            if event.event_hash != _compute_event_hash(event):
                return False
            prev_hash = event.event_hash
        return True

    def export_rubric(self) -> dict[str, dict[str, Any]]:
        """Export the explicit maturity rubric as a serializable dictionary."""
        return {
            level.value: entry.model_dump(mode="json") for level, entry in MATURITY_RUBRIC.items()
        }

    def _append_event(
        self,
        *,
        state: CapabilityMaturityState,
        action: str,
        from_maturity: MaturityLevel,
        to_maturity: MaturityLevel,
        from_status: LifecycleStatus,
        to_status: LifecycleStatus,
        actor: str,
        reason: str,
        evidence_ids: list[str],
        calibrated_confidence: float,
        timestamp: datetime,
    ) -> MaturityTransitionEvent:
        prev_hash = state.history[-1].event_hash if state.history else ""
        event = MaturityTransitionEvent(
            timestamp=timestamp,
            capability_id=state.capability_id,
            action=action,
            from_maturity=from_maturity,
            to_maturity=to_maturity,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            reason=reason,
            evidence_ids=list(evidence_ids),
            calibrated_confidence=calibrated_confidence,
            previous_event_hash=prev_hash,
        )
        event.event_hash = _compute_event_hash(event)
        state.history.append(event)
        return event
