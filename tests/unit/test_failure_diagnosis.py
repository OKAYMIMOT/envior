"""Unit tests for PR 14.6 — Failure diagnosis."""

from workers.testing.failure_diagnosis import (
    FailureCategory,
    FailureDiagnoser,
    classify_failure,
    extract_code_locations,
)


def test_classify_failure_categories():
    assert (
        classify_failure("ModuleNotFoundError: No module named 'foo'")
        == FailureCategory.SYNTAX_OR_IMPORT
    )
    assert (
        classify_failure("AssertionError: expected 200, got 500")
        == FailureCategory.ASSERTION_OR_LOGIC
    )
    assert classify_failure("KeyError: 'user_id'") == FailureCategory.RUNTIME_EXCEPTION
    assert (
        classify_failure("TimeoutError: request timed out") == FailureCategory.TIMEOUT_OR_RESOURCE
    )
    assert (
        classify_failure("ConnectionRefusedError: ECONNREFUSED")
        == FailureCategory.DEPENDENCY_OR_ENV
    )
    assert (
        classify_failure("Security policy violation: secret detected")
        == FailureCategory.SECURITY_OR_POLICY
    )
    assert classify_failure("Something weird happened") == FailureCategory.UNKNOWN


def test_extract_code_locations():
    trace = (
        "Traceback (most recent call last):\n"
        '  File "app/service.py", line 42, in handle_request\n'
        "    return repo.get(item_id)\n"
        '  File "app/repo.py", line 17, in get\n'
        "    raise KeyError(item_id)\n"
    )
    locs = extract_code_locations(trace)
    assert len(locs) == 2
    assert locs[0].file_path == "app/service.py"
    assert locs[0].line_number == 42
    assert locs[0].symbol == "handle_request"
    assert locs[1].file_path == "app/repo.py"
    assert locs[1].line_number == 17
    assert locs[1].symbol == "get"


def test_diagnose_confirmed_cause_with_trace_and_links():
    diagnoser = FailureDiagnoser()
    trace = (
        "Traceback (most recent call last):\n"
        '  File "workers/api/handler.py", line 88, in create_order\n'
        "    assert total > 0\n"
    )
    report = diagnoser.diagnose(
        failure_id="fail-101",
        error_message="AssertionError: total must be positive",
        stack_trace=trace,
        logs=["POST /orders -> 500"],
        requirement_ids=["REQ-14.6", "REQ-ORDER-1"],
        build_revision="rev-abc123",
    )

    assert report.failure_id == "fail-101"
    assert report.category == FailureCategory.ASSERTION_OR_LOGIC
    assert report.build_revision == "rev-abc123"
    assert report.requirement_ids == ["REQ-14.6", "REQ-ORDER-1"]
    assert report.logs == ["POST /orders -> 500"]
    assert len(report.traces) == 1
    assert len(report.code_locations) == 1
    assert report.has_confirmed_cause is True
    assert report.confirmed_cause is not None
    assert report.confirmed_cause.is_confirmed is True
    assert "workers/api/handler.py:88" in report.confirmed_cause.description
    assert report.candidate_explanations == []


def test_diagnose_candidate_explanations_when_ambiguous():
    diagnoser = FailureDiagnoser()
    report = diagnoser.diagnose(
        failure_id="fail-202",
        error_message="TimeoutError: worker did not respond within 30s",
        logs=["worker-3 heartbeat missed"],
        requirement_ids=["REQ-PERF-2"],
    )

    assert report.category == FailureCategory.TIMEOUT_OR_RESOURCE
    assert report.has_confirmed_cause is False
    assert report.confirmed_cause is None
    assert len(report.candidate_explanations) >= 2
    assert all(not c.is_confirmed for c in report.candidate_explanations)
    assert report.requirement_ids == ["REQ-PERF-2"]
