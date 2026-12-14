"""Unit tests for PR 4.4: Reproduction and calculation checks."""

from packages.failure_lab import (
    CalculationSpec,
    EnvironmentSpec,
    ReproductionChecker,
    ReproductionStatus,
)


def test_reproduction_matched_runner_records_metadata() -> None:
    checker = ReproductionChecker()
    env = EnvironmentSpec(python_version="3.13.17", packages={"numpy": "2.1.0"}, isolated=True)
    spec = CalculationSpec(
        calc_id="calc-001",
        name="Mean accuracy calculation",
        permitted=True,
        inputs={"scores": [0.8, 0.9, 1.0]},
        expected_output={"mean": 0.9, "count": 3},
        runner=lambda inp: {
            "mean": sum(inp["scores"]) / len(inp["scores"]),
            "count": len(inp["scores"]),
        },
    )

    record = checker.reproduce(spec, environment=env)

    assert record.status == ReproductionStatus.MATCHED
    assert record.diff.matched is True
    assert record.diff.differences == []
    assert record.environment.isolated is True
    assert record.versions == {"python": "3.13.17", "numpy": "2.1.0"}
    assert record.inputs == {"scores": [0.8, 0.9, 1.0]}
    assert record.output == {"mean": 0.9, "count": 3}


def test_reproduction_mismatched_script_reports_diffs() -> None:
    checker = ReproductionChecker()
    spec = CalculationSpec(
        calc_id="calc-002",
        name="Sum check",
        permitted=True,
        inputs={"values": [1, 2, 3]},
        expected_output={"total": 10},
        script="result = {'total': sum(inputs['values'])}",
    )

    record = checker.reproduce(spec)

    assert record.status == ReproductionStatus.MISMATCHED
    assert record.diff.matched is False
    assert record.output == {"total": 6}
    assert any("root.total: expected 10, got 6" in d for d in record.diff.differences)


def test_reproduction_denied_when_not_permitted() -> None:
    checker = ReproductionChecker()
    called = False

    def _should_not_run(_: dict) -> int:
        nonlocal called
        called = True
        return 42

    spec = CalculationSpec(
        calc_id="calc-003",
        name="Restricted experiment",
        permitted=False,
        inputs={"x": 1},
        expected_output=42,
        runner=_should_not_run,
    )

    record = checker.reproduce(spec)

    assert called is False
    assert record.status == ReproductionStatus.DENIED
    assert record.diff.matched is False
    assert record.error == "Calculation is not permitted."


def test_reproduction_error_captured_in_record() -> None:
    checker = ReproductionChecker()
    spec = CalculationSpec(
        calc_id="calc-004",
        name="Broken script",
        permitted=True,
        inputs={"x": 0},
        expected_output=1,
        script="result = 1 / inputs['x']",
    )

    record = checker.reproduce(spec)

    assert record.status == ReproductionStatus.ERROR
    assert record.diff.matched is False
    assert record.error is not None
    assert "division by zero" in record.error
