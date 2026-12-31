"""Unit and adversarial tests for P2-06: Capability maturity and promotion engine."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import pytest

from workers.intelligence.maturity_engine import (
    MATURITY_RUBRIC,
    CapabilityMaturityEngine,
    EvidenceRecord,
    EvidenceType,
    LifecycleStatus,
    MaturityLevel,
)

BASE_TIME = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
COMMIT_SHA = "a1b2c3d4e5f67890abcdef1234567890abcdef12"


def _sha256(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def _make_evidence(
    *,
    evidence_id: str,
    evidence_type: EvidenceType,
    passed: bool = True,
    independent: bool = True,
    producer: str = "envior-sandbox-ci",
    artifact_ref: str | None = None,
    artifact_sha256: str | None = None,
    commit_sha: str = COMMIT_SHA,
    collected_at: datetime = BASE_TIME,
    ttl_days: int | None = None,
    derived_from_ids: list[str] | None = None,
    critical_findings: int = 0,
) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=evidence_id,
        evidence_type=evidence_type,
        passed=passed,
        independent=independent,
        producer=producer,
        artifact_ref=artifact_ref
        if artifact_ref is not None
        else f"s3://envior-artifacts/{evidence_id}.json",
        artifact_sha256=artifact_sha256
        if artifact_sha256 is not None
        else _sha256(f"art-{evidence_id}"),
        commit_sha=commit_sha,
        collected_at=collected_at,
        ttl_days=ttl_days,
        derived_from_ids=list(derived_from_ids or []),
        critical_findings=critical_findings,
    )


class TestMaturityRubricAndDocumentationGate:
    def test_explicit_rubric_covers_l0_through_l5(self) -> None:
        engine = CapabilityMaturityEngine()
        rubric = engine.export_rubric()
        assert set(rubric.keys()) == {"L0", "L1", "L2", "L3", "L4", "L5"}
        assert MATURITY_RUBRIC[MaturityLevel.L0].verified is False
        assert MATURITY_RUBRIC[MaturityLevel.L1].verified is False
        assert MATURITY_RUBRIC[MaturityLevel.L2].verified is False
        assert MATURITY_RUBRIC[MaturityLevel.L3].verified is True
        assert MATURITY_RUBRIC[MaturityLevel.L4].verified is True
        assert MATURITY_RUBRIC[MaturityLevel.L5].verified is True

    def test_documentation_alone_cannot_become_verified(self) -> None:
        engine = CapabilityMaturityEngine()
        docs = [
            _make_evidence(
                evidence_id=f"doc-{i}",
                evidence_type=EvidenceType.DOCUMENTATION,
                independent=True,
                producer=f"doc-reviewer-{i}",
            )
            for i in range(10)
        ]
        state = engine.register(
            capability_id="cap-doc-only",
            name="doc-only-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=docs,
            now=BASE_TIME,
        )
        assert state.maturity == MaturityLevel.L1
        assert state.maturity.is_verified is False

        decision = engine.request_promotion("cap-doc-only", MaturityLevel.L3, now=BASE_TIME)
        assert decision.granted is False
        assert decision.resulting_maturity == MaturityLevel.L1
        assert any("documentation alone" in b.lower() for b in decision.blockers)
        assert any("independent test" in b.lower() for b in decision.blockers)


class TestIndependentTestsAndFullPromotionLadder:
    def test_self_test_only_cannot_reach_l3_without_independent_test(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-self-test",
            name="self-tested-cap",
            source_commit=COMMIT_SHA,
            license="Apache-2.0",
            initial_evidence=[
                _make_evidence(
                    evidence_id="self-1",
                    evidence_type=EvidenceType.SELF_TEST,
                    independent=False,
                    producer="author-ci",
                ),
                _make_evidence(
                    evidence_id="sec-1",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    independent=True,
                    producer="trivy-scanner",
                ),
            ],
            now=BASE_TIME,
        )
        decision = engine.request_promotion("cap-self-test", MaturityLevel.L3, now=BASE_TIME)
        assert decision.granted is False
        assert decision.resulting_maturity == MaturityLevel.L2
        assert any("independent test" in b.lower() for b in decision.blockers)

    def test_progression_from_l0_to_l3_l4_l5(self) -> None:
        engine = CapabilityMaturityEngine()
        state = engine.register(
            capability_id="cap-ladder",
            name="ladder-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            now=BASE_TIME,
        )
        assert state.maturity == MaturityLevel.L0

        # Add independent test + security scan -> L3
        res_l3 = engine.add_evidence(
            "cap-ladder",
            [
                _make_evidence(
                    evidence_id="ind-test-1",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    independent=True,
                    producer="envior-sandbox",
                ),
                _make_evidence(
                    evidence_id="sec-scan-1",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    independent=True,
                    producer="semgrep-ci",
                ),
            ],
            now=BASE_TIME,
        )
        assert res_l3.evaluated_maturity == MaturityLevel.L3
        assert res_l3.eligible_for_reuse is True

        # Add independent integration test -> L4
        res_l4 = engine.add_evidence(
            "cap-ladder",
            _make_evidence(
                evidence_id="int-test-1",
                evidence_type=EvidenceType.INTEGRATION_TEST,
                independent=True,
                producer="envior-integration-lab",
            ),
            now=BASE_TIME,
        )
        assert res_l4.evaluated_maturity == MaturityLevel.L4

        # Add benchmark without approval -> stays L4 until approved
        res_bench = engine.add_evidence(
            "cap-ladder",
            _make_evidence(
                evidence_id="bench-1",
                evidence_type=EvidenceType.BENCHMARK,
                independent=True,
                producer="envior-bench-runner",
            ),
            now=BASE_TIME,
        )
        assert res_bench.evaluated_maturity == MaturityLevel.L4
        assert any("approval" in b.lower() for b in res_bench.blockers_by_level["L5"])

        # Request L5 with governance approval -> L5
        decision_l5 = engine.request_promotion(
            "cap-ladder",
            MaturityLevel.L5,
            now=BASE_TIME,
            actor="release-mgr",
            approved_by="principal-reviewer",
        )
        assert decision_l5.granted is True
        assert decision_l5.resulting_maturity == MaturityLevel.L5

    def test_blocked_license_pins_maturity_at_l0(self) -> None:
        engine = CapabilityMaturityEngine()
        state = engine.register(
            capability_id="cap-gpl",
            name="gpl-cap",
            source_commit=COMMIT_SHA,
            license="AGPL-3.0",
            initial_evidence=[
                _make_evidence(evidence_id="t1", evidence_type=EvidenceType.INDEPENDENT_TEST),
                _make_evidence(evidence_id="s1", evidence_type=EvidenceType.SECURITY_SCAN),
            ],
            now=BASE_TIME,
        )
        assert state.maturity == MaturityLevel.L0


class TestStaleAndFailedEvidenceDemotion:
    def test_stale_evidence_demotes_verified_capability(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-stale",
            name="stale-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(
                    evidence_id="ind-1",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    collected_at=BASE_TIME,
                    ttl_days=30,
                ),
                _make_evidence(
                    evidence_id="sec-1",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    collected_at=BASE_TIME,
                    ttl_days=30,
                ),
                _make_evidence(
                    evidence_id="doc-1",
                    evidence_type=EvidenceType.DOCUMENTATION,
                    collected_at=BASE_TIME,
                    ttl_days=180,
                ),
            ],
            now=BASE_TIME,
        )
        assert engine.get_state("cap-stale").maturity == MaturityLevel.L3

        # Advance 45 days: test + security evidence expire, doc remains valid -> demoted to L1.
        res = engine.evaluate(
            "cap-stale", now=BASE_TIME + timedelta(days=45), reason="scheduled_recheck"
        )
        assert res.previous_maturity == MaturityLevel.L3
        assert res.evaluated_maturity == MaturityLevel.L1
        assert set(res.stale_evidence_ids) == {"ind-1", "sec-1"}
        assert res.transition_recorded is True
        assert engine.get_history("cap-stale")[-1].action == "demote"

    def test_failed_test_demotes_capability_below_verified(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-fail",
            name="fail-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(evidence_id="ind-1", evidence_type=EvidenceType.INDEPENDENT_TEST),
                _make_evidence(evidence_id="sec-1", evidence_type=EvidenceType.SECURITY_SCAN),
            ],
            now=BASE_TIME,
        )
        assert engine.get_state("cap-fail").maturity == MaturityLevel.L3

        res = engine.add_evidence(
            "cap-fail",
            _make_evidence(
                evidence_id="ind-2-fail",
                evidence_type=EvidenceType.INDEPENDENT_TEST,
                passed=False,
                collected_at=BASE_TIME + timedelta(hours=2),
            ),
            now=BASE_TIME + timedelta(hours=2),
        )
        assert res.evaluated_maturity.is_verified is False
        assert "ind-2-fail" in res.failed_evidence_ids
        assert engine.get_history("cap-fail")[-1].action == "demote"

    def test_critical_security_finding_demotes_to_l0(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-vuln",
            name="vuln-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(evidence_id="ind-1", evidence_type=EvidenceType.INDEPENDENT_TEST),
                _make_evidence(evidence_id="sec-1", evidence_type=EvidenceType.SECURITY_SCAN),
            ],
            now=BASE_TIME,
        )
        assert engine.get_state("cap-vuln").maturity == MaturityLevel.L3

        res = engine.add_evidence(
            "cap-vuln",
            _make_evidence(
                evidence_id="sec-2-crit",
                evidence_type=EvidenceType.SECURITY_SCAN,
                passed=False,
                critical_findings=2,
                collected_at=BASE_TIME + timedelta(hours=1),
            ),
            now=BASE_TIME + timedelta(hours=1),
        )
        assert res.evaluated_maturity == MaturityLevel.L0
        assert res.eligible_for_reuse is False

    def test_commit_sha_mismatch_marks_evidence_stale(self) -> None:
        engine = CapabilityMaturityEngine()
        old_commit = "1111111222222233333334444444555555566666"
        engine.register(
            capability_id="cap-commit",
            name="commit-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(
                    evidence_id="ind-old",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    commit_sha=old_commit,
                ),
                _make_evidence(
                    evidence_id="sec-old",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    commit_sha=old_commit,
                ),
            ],
            now=BASE_TIME,
        )
        res = engine.evaluate("cap-commit", now=BASE_TIME)
        assert res.evaluated_maturity == MaturityLevel.L0
        assert set(res.stale_evidence_ids) == {"ind-old", "sec-old"}


class TestAuditableHistoryAndLifecycle:
    def test_promotion_history_is_hash_chained_and_tamper_evident(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-audit",
            name="audit-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            now=BASE_TIME,
        )
        engine.request_promotion("cap-audit", MaturityLevel.L3, now=BASE_TIME, actor="dev-1")
        engine.add_evidence(
            "cap-audit",
            [
                _make_evidence(evidence_id="t1", evidence_type=EvidenceType.INDEPENDENT_TEST),
                _make_evidence(evidence_id="s1", evidence_type=EvidenceType.SECURITY_SCAN),
            ],
            now=BASE_TIME + timedelta(minutes=10),
            actor="ci-bot",
        )
        history = engine.get_history("cap-audit")
        assert [e.action for e in history] == ["evaluate", "reject_promotion", "promote"]
        assert engine.verify_history_integrity("cap-audit") is True

        # Tamper with an event and verify integrity check catches it.
        state = engine.get_state("cap-audit")
        state.history[1].reason = "tampered reason"
        assert engine.verify_history_integrity("cap-audit") is False

    def test_deprecation_blocks_promotion_and_preserves_evidence(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-dep",
            name="dep-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(evidence_id="t1", evidence_type=EvidenceType.INDEPENDENT_TEST),
                _make_evidence(evidence_id="s1", evidence_type=EvidenceType.SECURITY_SCAN),
            ],
            now=BASE_TIME,
        )
        dep_state = engine.deprecate(
            "cap-dep", reason="API v1 retired", actor="architect", now=BASE_TIME
        )
        assert dep_state.status == LifecycleStatus.DEPRECATED
        assert len(dep_state.evidence) == 2

        decision = engine.request_promotion("cap-dep", MaturityLevel.L4, now=BASE_TIME)
        assert decision.granted is False
        assert decision.evaluation.eligible_for_reuse is False
        assert engine.verify_history_integrity("cap-dep") is True

    def test_supersession_links_replacement_and_blocks_cycles(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-v1",
            name="cap-v1",
            version="1.0.0",
            source_commit=COMMIT_SHA,
            license="MIT",
            now=BASE_TIME,
        )
        engine.register(
            capability_id="cap-v2",
            name="cap-v2",
            version="2.0.0",
            source_commit=COMMIT_SHA,
            license="MIT",
            now=BASE_TIME,
        )
        v1 = engine.supersede(
            "cap-v1", "cap-v2", reason="Replaced by v2", actor="maintainer", now=BASE_TIME
        )
        assert v1.status == LifecycleStatus.SUPERSEDED
        assert v1.superseded_by == "cap-v2"
        assert "cap-v1" in engine.get_state("cap-v2").supersedes

        # Self-supersession and cyclic supersession must be rejected.
        with pytest.raises(ValueError, match="cannot supersede itself"):
            engine.supersede("cap-v2", "cap-v2", reason="loop")
        with pytest.raises(ValueError, match="Supersession cycle"):
            engine.supersede("cap-v2", "cap-v1", reason="reverse loop")


class TestConfidenceCalibration:
    def test_confidence_reflects_aging_and_diversity(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-cal",
            name="cal-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(
                    evidence_id="t1",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    collected_at=BASE_TIME,
                    ttl_days=60,
                ),
                _make_evidence(
                    evidence_id="s1",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    collected_at=BASE_TIME,
                    ttl_days=60,
                ),
            ],
            now=BASE_TIME,
        )
        fresh_eval = engine.evaluate("cap-cal", now=BASE_TIME)
        aged_eval = engine.evaluate("cap-cal", now=BASE_TIME + timedelta(days=50))
        assert (
            aged_eval.confidence.calibrated_confidence < fresh_eval.confidence.calibrated_confidence
        )
        assert aged_eval.confidence.staleness_penalty > fresh_eval.confidence.staleness_penalty

        # Adding diverse independent evidence raises calibrated confidence.
        boosted = engine.add_evidence(
            "cap-cal",
            [
                _make_evidence(
                    evidence_id="int-1",
                    evidence_type=EvidenceType.INTEGRATION_TEST,
                    collected_at=BASE_TIME,
                ),
                _make_evidence(
                    evidence_id="doc-1",
                    evidence_type=EvidenceType.DOCUMENTATION,
                    collected_at=BASE_TIME,
                ),
            ],
            now=BASE_TIME,
        )
        assert boosted.confidence.diversity_factor > fresh_eval.confidence.diversity_factor
        assert (
            boosted.confidence.calibrated_confidence > fresh_eval.confidence.calibrated_confidence
        )


class TestAdversarialFabricatedAndCircularEvidence:
    def test_rejects_fabricated_digest_placeholder_ref_and_future_timestamp(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-adv-fab",
            name="adv-fab-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(
                    evidence_id="fab-zero-sha",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    artifact_sha256="0" * 64,
                ),
                _make_evidence(
                    evidence_id="fab-placeholder-ref",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    artifact_ref="placeholder",
                ),
                _make_evidence(
                    evidence_id="fab-future",
                    evidence_type=EvidenceType.INTEGRATION_TEST,
                    collected_at=BASE_TIME + timedelta(hours=2),
                ),
            ],
            now=BASE_TIME,
        )
        res = engine.evaluate("cap-adv-fab", now=BASE_TIME)
        assert res.evaluated_maturity == MaturityLevel.L0
        assert res.valid_evidence_ids == []
        violation_kinds = {v.kind for v in res.integrity_violations}
        assert violation_kinds == {
            "fabricated_digest",
            "fabricated_artifact_ref",
            "fabricated_timestamp",
        }
        assert res.confidence.integrity_penalty > 0.0

    def test_rejects_replayed_artifact_digest_across_evidence_types(self) -> None:
        engine = CapabilityMaturityEngine()
        shared_digest = _sha256("same-artifact-bytes")
        engine.register(
            capability_id="cap-replay",
            name="replay-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(
                    evidence_id="orig-test",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    artifact_sha256=shared_digest,
                ),
                _make_evidence(
                    evidence_id="replayed-sec",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    artifact_sha256=shared_digest,
                ),
            ],
            now=BASE_TIME,
        )
        res = engine.evaluate("cap-replay", now=BASE_TIME)
        assert res.evaluated_maturity.is_verified is False
        assert any(
            v.evidence_id == "replayed-sec" and v.kind == "replayed_evidence"
            for v in res.integrity_violations
        )

    def test_rejects_circular_self_attestation(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-self-attest",
            name="payment-router",
            author="alice-dev",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(
                    evidence_id="self-test-claim",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    independent=True,
                    producer="alice-dev",
                ),
                _make_evidence(
                    evidence_id="self-sec-claim",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    independent=True,
                    producer="payment-router",
                ),
            ],
            now=BASE_TIME,
        )
        res = engine.evaluate("cap-self-attest", now=BASE_TIME)
        assert res.evaluated_maturity == MaturityLevel.L0
        assert len(res.integrity_violations) == 2
        assert all(v.kind == "circular_self_attestation" for v in res.integrity_violations)

    def test_rejects_direct_and_multi_hop_circular_evidence_chains(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-cycle",
            name="cycle-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(
                    evidence_id="ev-self-loop",
                    evidence_type=EvidenceType.DOCUMENTATION,
                    derived_from_ids=["ev-self-loop"],
                ),
                _make_evidence(
                    evidence_id="ev-a",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    derived_from_ids=["ev-c"],
                ),
                _make_evidence(
                    evidence_id="ev-b",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    derived_from_ids=["ev-a"],
                ),
                _make_evidence(
                    evidence_id="ev-c",
                    evidence_type=EvidenceType.INTEGRATION_TEST,
                    derived_from_ids=["ev-b"],
                ),
            ],
            now=BASE_TIME,
        )
        res = engine.evaluate("cap-cycle", now=BASE_TIME)
        assert res.evaluated_maturity == MaturityLevel.L0
        assert res.valid_evidence_ids == []
        cyclic_ids = {
            v.evidence_id for v in res.integrity_violations if v.kind == "circular_evidence"
        }
        assert cyclic_ids == {"ev-self-loop", "ev-a", "ev-b", "ev-c"}

    def test_rejects_evidence_laundered_from_failed_or_missing_lineage(self) -> None:
        engine = CapabilityMaturityEngine()
        engine.register(
            capability_id="cap-launder",
            name="launder-cap",
            source_commit=COMMIT_SHA,
            license="MIT",
            initial_evidence=[
                _make_evidence(
                    evidence_id="failed-parent",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    passed=False,
                ),
                _make_evidence(
                    evidence_id="laundered-pass",
                    evidence_type=EvidenceType.INDEPENDENT_TEST,
                    passed=True,
                    derived_from_ids=["failed-parent"],
                ),
                _make_evidence(
                    evidence_id="dangling-pass",
                    evidence_type=EvidenceType.SECURITY_SCAN,
                    passed=True,
                    derived_from_ids=["nonexistent-id"],
                ),
            ],
            now=BASE_TIME,
        )
        res = engine.evaluate("cap-launder", now=BASE_TIME)
        assert res.evaluated_maturity == MaturityLevel.L0
        kinds_by_id = {v.evidence_id: v.kind for v in res.integrity_violations}
        assert kinds_by_id["laundered-pass"] == "tainted_lineage"
        assert kinds_by_id["dangling-pass"] == "dangling_lineage"
