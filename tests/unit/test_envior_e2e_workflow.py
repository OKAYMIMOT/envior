"""Unit tests for PR 9.8: ENVIOR integration E2E workflow."""

from packages.envior_integration import (
    CapabilityCatalog,
    CapabilityRecord,
    CredentialProvider,
    EngineeringStatus,
    EnviorIntegrationAdapter,
    EnviorIntegrationWorkflow,
    JobStatus,
    JobType,
    PermissionScope,
    ProblemDossier,
    ResearchValidity,
    ServiceIdentity,
    WorkspaceInput,
)


def _make_adapter() -> EnviorIntegrationAdapter:
    identity = ServiceIdentity(
        service_id="discovery-network",
        allowed_scopes=frozenset(
            {
                PermissionScope.PLAN_CREATE,
                PermissionScope.WORKSPACE_CREATE,
                PermissionScope.JOB_SUBMIT,
                PermissionScope.CAPABILITY_READ,
            }
        ),
    )
    return EnviorIntegrationAdapter(
        base_url="http://localhost:8000",
        credentials=CredentialProvider(token="test-token"),
        identity=identity,
    )


def _make_catalog() -> CapabilityCatalog:
    catalog = CapabilityCatalog()
    catalog.register(
        CapabilityRecord(
            capability_id="instructor-data-models",
            name="Instructor Data Models",
            maturity_level="L3",
            version="1.0.0",
            license_id="MIT",
            source_commit="abc1234",
            provenance_uri="https://github.com/567-labs/instructor",
        )
    )
    catalog.register(
        CapabilityRecord(
            capability_id="instructor-api-subsystem",
            name="Instructor API Subsystem",
            maturity_level="L3",
            version="1.0.0",
            license_id="MIT",
            source_commit="abc1234",
            provenance_uri="https://github.com/567-labs/instructor",
        )
    )
    return catalog


def test_e2e_investigation_to_prototype_happy_path() -> None:
    workflow = EnviorIntegrationWorkflow(
        adapter=_make_adapter(),
        catalog=_make_catalog(),
    )
    dossier = ProblemDossier(
        dossier_id="dos-9801",
        title="Structured output extraction prototype",
        problem_statement=(
            "Validate structured extraction using L3-verified instructor capabilities."
        ),
        requested_capabilities=("instructor-data-models", "instructor-api-subsystem"),
        workspace_inputs=(WorkspaceInput(name="src/main.py", content="print('ok')\n"),),
    )

    result = workflow.run(dossier)

    assert result.request.metadata["dossier_id"] == "dos-9801"
    assert result.validation.is_accepted is True
    assert result.plan.request_id == result.request.request_id
    assert result.workspace.network_policy is not None
    assert len(result.jobs) == 4
    assert {j.job_type for j in result.jobs} == {
        JobType.BUILD,
        JobType.TEST,
        JobType.SCAN,
        JobType.BENCHMARK,
    }
    assert all(j.status == JobStatus.SUCCEEDED for j in result.jobs)
    assert result.experiment_run.engineering_status == EngineeringStatus.TESTS_PASSED
    assert result.experiment_run.research_validity == ResearchValidity.SUPPORTED
    assert result.repair_session is None
    assert result.review.approved is True
    assert len(result.audit_events) >= 2


def test_e2e_workflow_triggers_repair_on_failure() -> None:
    workflow = EnviorIntegrationWorkflow(
        adapter=_make_adapter(),
        catalog=_make_catalog(),
    )
    dossier = ProblemDossier(
        dossier_id="dos-9802",
        title="Repairable prototype",
        problem_statement="Verify bounded repair runs when initial test fails.",
        requested_capabilities=("instructor-data-models",),
    )

    calls = {"test_count": 0}

    def runner(job):
        if job.job_type == JobType.TEST:
            calls["test_count"] += 1
            if calls["test_count"] == 1:
                return False, "initial test failed", {"duration_ms": 12.0}
        return True, f"{job.job_type.value} passed", {"duration_ms": 10.0}

    result = workflow.run(dossier, job_runner=runner, run_repair_on_failure=True)

    assert result.repair_session is not None
    assert len(result.repair_session.iterations) == 1
    assert result.review.approved is True
    assert result.review.engineering_status == EngineeringStatus.TESTS_PASSED
