"""PR 4.4: Reproduction and calculation checks for FAILURE LAB."""

from __future__ import annotations

import copy
import math
import platform
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ReproductionStatus(StrEnum):
    MATCHED = "matched"
    MISMATCHED = "mismatched"
    DENIED = "denied"
    ERROR = "error"


@dataclass(frozen=True)
class EnvironmentSpec:
    """Isolated environment metadata for a reproduction run."""

    python_version: str = field(default_factory=lambda: sys.version.split()[0])
    platform_name: str = field(default_factory=platform.platform)
    packages: dict[str, str] = field(default_factory=dict)
    isolated: bool = True


@dataclass(frozen=True)
class CalculationSpec:
    """Permitted calculation, script, or experiment to re-run."""

    calc_id: str
    name: str
    permitted: bool
    inputs: dict[str, Any]
    expected_output: Any
    runner: Callable[[dict[str, Any]], Any] | None = None
    script: str | None = None


@dataclass(frozen=True)
class OutputDiff:
    """Comparison between original expected output and reproduced output."""

    matched: bool
    expected: Any
    actual: Any
    differences: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ReproductionRecord:
    """Full reproduction record with environment, versions, inputs, and diffs."""

    calc_id: str
    status: ReproductionStatus
    environment: EnvironmentSpec
    versions: dict[str, str]
    inputs: dict[str, Any]
    output: Any
    diff: OutputDiff
    error: str | None = None


def _compare_outputs(
    expected: Any, actual: Any, path: str = "root", tol: float = 1e-9
) -> list[str]:
    """Recursively compare expected and actual outputs, returning human-readable diffs."""
    if isinstance(expected, float) and isinstance(actual, (int, float)):
        if math.isclose(expected, float(actual), rel_tol=tol, abs_tol=tol):
            return []
        return [f"{path}: expected {expected}, got {actual}"]

    if type(expected) is not type(actual) and not (
        isinstance(expected, (int, float)) and isinstance(actual, (int, float))
    ):
        return [f"{path}: type mismatch ({type(expected).__name__} vs {type(actual).__name__})"]

    if isinstance(expected, dict):
        diffs: list[str] = []
        all_keys = sorted(set(expected.keys()) | set(actual.keys()), key=str)
        for key in all_keys:
            if key not in expected:
                diffs.append(f"{path}.{key}: unexpected key with value {actual[key]!r}")
            elif key not in actual:
                diffs.append(f"{path}.{key}: missing key (expected {expected[key]!r})")
            else:
                diffs.extend(_compare_outputs(expected[key], actual[key], f"{path}.{key}", tol))
        return diffs

    if isinstance(expected, list):
        if len(expected) != len(actual):
            return [f"{path}: length mismatch ({len(expected)} vs {len(actual)})"]
        diffs = []
        for idx, (exp_item, act_item) in enumerate(zip(expected, actual, strict=True)):
            diffs.extend(_compare_outputs(exp_item, act_item, f"{path}[{idx}]", tol))
        return diffs

    if expected != actual:
        return [f"{path}: expected {expected!r}, got {actual!r}"]
    return []


class ReproductionChecker:
    """Re-runs permitted calculations in isolation and compares outputs."""

    _SAFE_BUILTINS: dict[str, Any] = {
        "abs": abs,
        "all": all,
        "any": any,
        "bool": bool,
        "dict": dict,
        "float": float,
        "int": int,
        "len": len,
        "list": list,
        "max": max,
        "min": min,
        "range": range,
        "round": round,
        "str": str,
        "sum": sum,
        "tuple": tuple,
        "zip": zip,
    }

    def __init__(self, float_tolerance: float = 1e-9) -> None:
        self._float_tolerance = float_tolerance

    def reproduce(
        self,
        spec: CalculationSpec,
        environment: EnvironmentSpec | None = None,
    ) -> ReproductionRecord:
        env = environment or EnvironmentSpec()
        versions = {"python": env.python_version, **env.packages}
        isolated_inputs = copy.deepcopy(spec.inputs)

        if not spec.permitted:
            diff = OutputDiff(
                matched=False,
                expected=spec.expected_output,
                actual=None,
                differences=["Execution denied: calculation is not permitted."],
            )
            return ReproductionRecord(
                calc_id=spec.calc_id,
                status=ReproductionStatus.DENIED,
                environment=env,
                versions=versions,
                inputs=isolated_inputs,
                output=None,
                diff=diff,
                error="Calculation is not permitted.",
            )

        try:
            if spec.runner is not None:
                actual = spec.runner(isolated_inputs)
            elif spec.script is not None:
                namespace: dict[str, Any] = {
                    "__builtins__": self._SAFE_BUILTINS,
                    "inputs": isolated_inputs,
                }
                exec(compile(spec.script, f"<calc:{spec.calc_id}>", "exec"), namespace, namespace)
                actual = namespace.get("result")
            else:
                raise ValueError("CalculationSpec must provide either 'runner' or 'script'.")
        except Exception as exc:
            diff = OutputDiff(
                matched=False,
                expected=spec.expected_output,
                actual=None,
                differences=[f"Execution error: {exc}"],
            )
            return ReproductionRecord(
                calc_id=spec.calc_id,
                status=ReproductionStatus.ERROR,
                environment=env,
                versions=versions,
                inputs=isolated_inputs,
                output=None,
                diff=diff,
                error=str(exc),
            )

        differences = _compare_outputs(spec.expected_output, actual, tol=self._float_tolerance)
        matched = len(differences) == 0
        diff = OutputDiff(
            matched=matched,
            expected=spec.expected_output,
            actual=actual,
            differences=differences,
        )
        return ReproductionRecord(
            calc_id=spec.calc_id,
            status=ReproductionStatus.MATCHED if matched else ReproductionStatus.MISMATCHED,
            environment=env,
            versions=versions,
            inputs=isolated_inputs,
            output=actual,
            diff=diff,
        )
