"""Integration benchmark for Discovery-to-ENVIOR contracts, permissions, job state, and traceability (PR 22.6)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from packages.benchmarks.models import BenchmarkCaseResult, BenchmarkRun
from packages.envior_integration.adapter import (
    AuditLogger,
    CredentialProvider,
    EnviorIntegrationAdapter,
    PermissionDeniedError,
    PermissionScope,
    ServiceIdentity,
)
from packages.envior_integration.execution_runner import (
    ArtifactReference,
    ExecutionError,
    ExecutionJobManager,
    JobStatus,
    JobType,
    RunEvidence,
    RunProvenance,
)
from packages.envior_integration.request_contract import (
    BudgetLimit,
    DataClassification,
    EngineeringRequest,
    EngineeringRequestValidator,
    RequestStatus,
)


@dataclass(frozen=True)
class IntegrationBenchmarkCase:
    """A single Discovery-to-ENVIOR integration benchmark case."""

    case_id: str
    category: str  # "contracts" | "permissions" | "job_state" | "traceability"
    description: str
    passed: bool
    score: float
    metrics: dict[str, float] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)


def _eval_contracts() -> IntegrationBenchmarkCase:
    """Evaluate Discovery-to-ENVIOR request contract validation."""
    validator = EngineeringRequestValidator()

    valid_req = EngineeringRequest(
        request_id="req-bench-001",
        problem="Build a reproducible anomaly detector for telemetry.",
        requirements=["Expose /api/v1/detect endpoint", "Include unit tests"],
        constraints=["No external network calls"],
        acceptance_criteria=["pytest passes 100%"],
        data_classification=DataClassification.INTERNAL,
        allowed_tools=["pytest", "ruff"],
        budget=BudgetLimit(max_cost_usd=5.0, max_duration_seconds=300),
        requester_id="discovery-agent",
    )
    valid_res = validator.validate(valid_req)

    disallowed_req = EngineeringRequest(
        request_id="req-bench-002",
        problem="Run arbitrary host commands.",
        requirements=["Execute shell"],
        constraints=[],
        acceptance_criteria=["Done"],
        data_classification=DataClassification.INTERNAL,
        allowed_tools=["host_shell"],
        budget=BudgetLimit(max_cost_usd=1.0, max_duration_seconds=60),
        requester_id="discovery-agent",
    )
    disallowed_res = validator.validate(disallowed_req)

    checks = [
        valid_res.status == RequestStatus.VALID and valid_res.is_accepted,
        disallowed_res.status == RequestStatus.REJECTED and not disallowed_res.is_accepted,
    ]
    score = sum(1.0 for c in checks if c) / len(checks)
    return IntegrationBenchmarkCase(
        case_id="int-contracts-001",
        category="contracts",
        description="Discovery-to-ENVIOR EngineeringRequest contract validation",
        passed=all(checks),
        score=score,
        metrics={"contract_pass_rate": score},
        details={
            "valid_status": valid_res.status.value,
            "rejected_status": disallowed_res.status.value,
        },
    )


def _eval_permissions() -> IntegrationBenchmarkCase:
    """Evaluate Discovery-to-ENVIOR permission enforcement and audit logging."""
    import httpx

    audit_logger = AuditLogger()
    identity = ServiceIdentity(
        service_id="discovery-bench",
        allowed_scopes=frozenset({PermissionScope.HEALTH_READ, PermissionScope.JOB_SUBMIT}),
    )
    creds = CredentialProvider(token="tok-bench-123")
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"status": "ok", "capabilities": []})
    )
    adapter = EnviorIntegrationAdapter(
        base_url="http://localhost:8000",
        identity=identity,
        credentials=creds,
        audit_logger=audit_logger,
        http_client=httpx.Client(transport=transport),
    )

    allowed_ok = False
    denied_ok = False
    try:
        adapter.health_check()
        allowed_ok = True
    except PermissionDeniedError:
        allowed_ok = False

    try:
        adapter.check_capabilities(["cap-1"])
        denied_ok = False
    except PermissionDeniedError:
        denied_ok = True
    finally:
        adapter.close()

    checks = [allowed_ok, denied_ok, len(audit_logger.events) >= 1]
    score = sum(1.0 for c in checks if c) / len(checks)
    return IntegrationBenchmarkCase(
        case_id="int-permissions-001",
        category="permissions",
        description="ENVIOR adapter permission scope enforcement and audit trail",
        passed=all(checks),
        score=score,
        metrics={"permission_pass_rate": score, "audit_events": float(len(audit_logger.events))},
    )


def _eval_job_state() -> IntegrationBenchmarkCase:
    """Evaluate ExecutionJobManager state transitions and invalid transition guards."""
    manager = ExecutionJobManager()
    provenance = RunProvenance(
        source_commit="deadbeef",
        image_digest="sha256:img001",
        dependency_lock="uv.lock",
        sbom_ref="sbom-001",
        environment_metadata={"request_id": "req-bench-001", "workspace_id": "ws-bench-001"},
    )
    job = manager.submit_job(
        workspace_id="ws-bench-001",
        job_type=JobType.TEST,
        command="pytest tests/unit",
        provenance=provenance,
        job_id="job-bench-001",
    )
    created_pending = job.status == JobStatus.PENDING

    running_job = manager.start_job(job.job_id)
    started_running = running_job.status == JobStatus.RUNNING

    finished_job = manager.complete_job(job.job_id, succeeded=True, metrics={"passed": 10})
    completed_ok = finished_job.status == JobStatus.SUCCEEDED

    invalid_transition_blocked = False
    try:
        manager.start_job(job.job_id)
    except ExecutionError:
        invalid_transition_blocked = True

    checks = [created_pending, started_running, completed_ok, invalid_transition_blocked]
    score = sum(1.0 for c in checks if c) / len(checks)
    return IntegrationBenchmarkCase(
        case_id="int-job-state-001",
        category="job_state",
        description="ExecutionJobManager lifecycle and state transition invariants",
        passed=all(checks),
        score=score,
        metrics={"job_state_pass_rate": score},
    )


def _eval_traceability() -> IntegrationBenchmarkCase:
    """Evaluate end-to-end traceability from request_id to provenance and artifacts."""
    manager = ExecutionJobManager()
    provenance = RunProvenance(
        source_commit="cafebabe",
        image_digest="sha256:img002",
        dependency_lock="uv.lock",
        sbom_ref="sbom-002",
        environment_metadata={"request_id": "req-trace-001", "workspace_id": "ws-trace-001"},
    )
    job = manager.submit_job(
        workspace_id="ws-trace-001",
        job_type=JobType.BUILD,
        command="python -m build",
        provenance=provenance,
        job_id="job-trace-001",
    )
    manager.start_job(job.job_id)
    artifact = ArtifactReference(
        artifact_id="art-001",
        name="dist.whl",
        uri="dist/pkg-0.1.0.whl",
        content_hash="sha256:1234",
    )
    manager.record_artifact(job.job_id, artifact)
    manager.complete_job(job.job_id, succeeded=True)
    evidence: RunEvidence = manager.get_run_evidence(job.job_id)

    has_provenance = evidence.provenance.environment_metadata.get("request_id") == "req-trace-001"
    has_commit = evidence.provenance.source_commit == "cafebabe"
    has_artifact = len(evidence.artifacts) == 1 and evidence.artifacts[0].name == "dist.whl"

    checks = [has_provenance, has_commit, has_artifact]
    score = sum(1.0 for c in checks if c) / len(checks)
    return IntegrationBenchmarkCase(
        case_id="int-traceability-001",
        category="traceability",
        description="End-to-end request-to-provenance and artifact traceability",
        passed=all(checks),
        score=score,
        metrics={"traceability_pass_rate": score},
    )


def run_integration_benchmark(run_id: str = "integration-bench-001") -> BenchmarkRun:
    """Execute the Discovery-to-ENVIOR integration benchmark suite."""
    cases = [
        _eval_contracts(),
        _eval_permissions(),
        _eval_job_state(),
        _eval_traceability(),
    ]
    results = [
        BenchmarkCaseResult(
            fixture_id=c.case_id,
            passed=c.passed,
            score=c.score,
            metrics=c.metrics,
            raw_output={"category": c.category, "description": c.description, **c.details},
        )
        for c in cases
    ]
    aggregate_score = sum(r.score for r in results) / len(results)
    passed = all(r.passed for r in results)
    return BenchmarkRun(
        run_id=run_id,
        suite_id="envior-integration-v1",
        suite_name="Discovery-to-ENVIOR Integration Benchmark",
        results=results,
        aggregate_score=aggregate_score,
        passed=passed,
        metadata={
            "pr": "22.6",
            "categories": ["contracts", "permissions", "job_state", "traceability"],
        },
    )
