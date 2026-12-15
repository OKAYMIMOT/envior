"""Unit and API tests for P4-04 — Performance and Resource Verification."""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from packages.common_models.performance_verification import (
    ConcurrencyBackpressureBudget,
    DatabaseQueryBudget,
    DatabaseQueryRecord,
    FrontendMetricsSample,
    FrontendPerformanceBudget,
    LatencyThroughputBudget,
    PerformanceVerificationPlan,
    ResourceLimitBudget,
    WorkloadAssumptions,
    WorkloadType,
)
from workers.testing.performance_verifier import (
    L3_VERIFIED_CAPABILITIES,
    BackpressureRejectedError,
    ConcurrencyBackpressureVerifier,
    DatabaseQueryProfiler,
    FrontendPerformanceChecker,
    PerformancePlanValidationError,
    PerformanceVerificationHarness,
    ResourceLimitVerifier,
    WorkloadLoadTester,
    compute_reproducibility_fingerprint,
    normalize_sql,
    to_independent_gate_evidence,
    validate_performance_plan,
)

# Ensure apps/control-plane is importable for API route tests
_CONTROL_PLANE_DIR = str(Path(__file__).resolve().parents[2] / "apps" / "control-plane")
if _CONTROL_PLANE_DIR not in sys.path:
    sys.path.insert(0, _CONTROL_PLANE_DIR)

from app.performance_verification_routes import (  # noqa: E402
    reset_performance_verification_registry,
)

from app.main import app as control_plane_app  # noqa: E402


def _make_assumptions(**overrides: object) -> WorkloadAssumptions:
    defaults: dict[str, object] = {
        "project_slug": "atlasdesk-api",
        "commit_sha": "abc1234def",
        "build_id": "build-2026-04-01",
        "workload_type": WorkloadType.MIXED_CRUD,
        "expected_rps": 50.0,
        "peak_concurrent_users": 25,
        "dataset_size_rows": 5000,
        "payload_size_bytes": 512,
    }
    defaults.update(overrides)
    return WorkloadAssumptions(**defaults)


class TestWorkloadAssumptionsAndPlanValidation:
    def test_assumptions_require_non_empty_project_commit_build(self) -> None:
        with pytest.raises(ValidationError):
            _make_assumptions(commit_sha="   ")
        with pytest.raises(ValidationError):
            _make_assumptions(build_id="")
        with pytest.raises(ValidationError):
            _make_assumptions(expected_rps=0.0)

    def test_inconsistent_percentile_budgets_fail_validation(self) -> None:
        plan = PerformanceVerificationPlan(
            assumptions=_make_assumptions(),
            load_budget=LatencyThroughputBudget(
                max_p50_latency_ms=100.0,
                max_p95_latency_ms=50.0,
            ),
        )
        validation = validate_performance_plan(plan)
        assert validation.valid is False
        assert any("max_p50_latency_ms" in issue.message for issue in validation.issues)

        harness = PerformanceVerificationHarness()
        with pytest.raises(PerformancePlanValidationError):
            harness.verify(plan)


class TestWorkloadLoadTests:
    def test_load_test_records_p50_p95_p99_and_passes_budget(self) -> None:
        tester = WorkloadLoadTester()
        budget = LatencyThroughputBudget(
            max_p50_latency_ms=50.0,
            max_p95_latency_ms=100.0,
            max_p99_latency_ms=150.0,
            min_throughput_rps=50.0,
            max_error_rate=0.0,
        )
        result = tester.run_workload(
            workload_name="health_read",
            workload_type=WorkloadType.API_READ,
            operation=lambda: sum(range(20)),
            iterations=30,
            budget=budget,
            build_revision="abc1234def:build-1",
            concurrency=2,
        )
        assert result.passed is True
        assert result.successful_requests == 30
        assert result.latency.min_ms <= result.latency.p50_ms <= result.latency.p95_ms
        assert result.latency.p95_ms <= result.latency.p99_ms <= result.latency.max_ms
        assert result.throughput_rps > 0.0

    def test_load_test_fails_when_p95_latency_budget_breached(self) -> None:
        tester = WorkloadLoadTester()
        budget = LatencyThroughputBudget(
            max_p50_latency_ms=1.0,
            max_p95_latency_ms=2.0,
            max_p99_latency_ms=3.0,
        )
        result = tester.run_workload(
            workload_name="slow_endpoint",
            workload_type=WorkloadType.API_WRITE,
            operation=lambda: time.sleep(0.01),
            iterations=6,
            budget=budget,
            build_revision="abc1234def:build-2",
        )
        assert result.passed is False
        violated_metrics = {v.metric for v in result.violations}
        assert "p95_latency_ms" in violated_metrics
        assert "p99_latency_ms" in violated_metrics


class TestResourceLimits:
    def test_memory_limit_breach_fails_resource_gate(self) -> None:
        verifier = ResourceLimitVerifier()
        retained: list[bytes] = []

        def _alloc() -> None:
            retained.append(b"A" * (128 * 1024))  # 128 KB

        result = verifier.profile(
            operation=_alloc,
            budget=ResourceLimitBudget(max_peak_memory_kb=32.0),
            iterations=2,
        )
        assert result.passed is False
        assert result.peak_memory_kb > 32.0
        assert any(v.metric == "peak_memory_kb" for v in result.violations)
        retained.clear()

    def test_cpu_time_limit_breach_fails_resource_gate(self) -> None:
        verifier = ResourceLimitVerifier()

        def _cpu_burn() -> int:
            total = 0
            for i in range(400_000):
                total += i * i
            return total

        result = verifier.profile(
            operation=_cpu_burn,
            budget=ResourceLimitBudget(max_cpu_time_ms=0.001),
            iterations=1,
        )
        assert result.passed is False
        assert any(v.metric == "cpu_time_ms" for v in result.violations)


class TestDatabaseQueryProfiling:
    def test_sqlite_profiler_detects_n_plus_one_and_full_table_scan(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, category TEXT)")
        conn.executemany(
            "INSERT INTO items (name, category) VALUES (?, ?)",
            [(f"item-{i}", f"cat-{i % 3}") for i in range(50)],
        )
        conn.commit()

        profiler = DatabaseQueryProfiler()
        # Unindexed category lookup triggers SCAN items + repeated 6 times triggers N+1
        queries = [
            ("SELECT * FROM items WHERE category = ?", (f"cat-{i % 3}",)) for i in range(6)
        ]
        result = profiler.profile_sqlite_queries(
            connection=conn,
            queries=queries,
            budget=DatabaseQueryBudget(
                max_query_count=10,
                max_n_plus_one_repeats=5,
                disallow_full_table_scans=True,
            ),
        )
        conn.close()

        assert result.passed is False
        assert result.query_count == 6
        assert len(result.n_plus_one_patterns) == 1
        assert len(result.full_table_scan_queries) == 6
        metrics = {v.metric for v in result.violations}
        assert "n_plus_one_repeats" in metrics
        assert "full_table_scans" in metrics

    def test_sqlite_profiler_passes_indexed_query(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO items (id, name) VALUES (1, 'alpha')")
        conn.commit()

        profiler = DatabaseQueryProfiler()
        result = profiler.profile_sqlite_queries(
            connection=conn,
            queries=[("SELECT name FROM items WHERE id = ?", (1,))],
            budget=DatabaseQueryBudget(
                max_query_count=5,
                max_single_query_ms=100.0,
                max_n_plus_one_repeats=5,
                disallow_full_table_scans=True,
            ),
        )
        conn.close()

        assert result.passed is True
        assert result.full_table_scan_queries == []
        assert normalize_sql("SELECT * FROM items WHERE id = 42 AND name = 'foo'") == (
            "SELECT * FROM ITEMS WHERE ID = ? AND NAME = ?"
        )


class TestFrontendPerformanceChecks:
    def test_measure_html_route_and_budget_breach(self) -> None:
        checker = FrontendPerformanceChecker()
        html = (
            "<html><head>"
            '<link rel="stylesheet" href="/a.css">'
            '<script src="/app.js"></script>'
            '</head><body><img src="/hero.png">'
            + ("<p>content</p>" * 500)
            + "</body></html>"
        )
        sample = checker.measure_html_route(
            route="/dashboard",
            fetch_html=lambda: html,
            dom_content_loaded_ms=420.0,
            lcp_ms=2900.0,
            cls=0.18,
        )
        assert sample.asset_count == 3
        assert sample.bundle_size_kb > 5.0

        # Tight budget should fail LCP, CLS, and bundle size
        res = checker.evaluate_samples(
            samples=[sample],
            budget=FrontendPerformanceBudget(
                max_ttfb_ms=500.0,
                max_dom_content_loaded_ms=500.0,
                max_lcp_ms=2500.0,
                max_cls=0.1,
                max_bundle_size_kb=2.0,
                max_asset_count=5,
            ),
        )
        assert res.passed is False
        metrics = {v.metric for v in res.violations}
        assert {"lcp_ms", "cls", "bundle_size_kb"}.issubset(metrics)


class TestConcurrencyAndBackpressure:
    def test_graceful_backpressure_shedding_passes(self) -> None:
        verifier = ConcurrencyBackpressureVerifier()
        counter = {"n": 0}

        def _op() -> None:
            counter["n"] += 1
            if counter["n"] % 4 == 0:
                raise BackpressureRejectedError("429 Too Many Requests")
            time.sleep(0.002)

        res = verifier.verify(
            operation=_op,
            budget=ConcurrencyBackpressureBudget(
                concurrency_levels=[1, 4],
                max_rejection_rate=0.5,
                max_error_rate=0.0,
                require_graceful_shedding=True,
            ),
            requests_per_level=12,
        )
        assert res.backpressure_triggered is True
        assert res.graceful_shedding_verified is True
        assert res.passed is True
        assert len(res.levels) == 2

    def test_unhandled_errors_fail_backpressure_gate(self) -> None:
        verifier = ConcurrencyBackpressureVerifier()

        def _failing_op() -> None:
            raise RuntimeError("boom")

        res = verifier.verify(
            operation=_failing_op,
            budget=ConcurrencyBackpressureBudget(
                concurrency_levels=[2],
                max_error_rate=0.0,
                require_graceful_shedding=True,
            ),
            requests_per_level=4,
        )
        assert res.passed is False
        metrics = {v.metric for v in res.violations}
        assert "error_rate" in metrics
        assert "graceful_shedding" in metrics


class TestHarnessReproducibilityAndGateEvidence:
    def test_reproducibility_fingerprint_tied_to_commit_and_build(self) -> None:
        plan_a = PerformanceVerificationPlan(assumptions=_make_assumptions(commit_sha="1111aaaa"))
        plan_a_copy = PerformanceVerificationPlan(
            assumptions=_make_assumptions(commit_sha="1111aaaa")
        )
        plan_b = PerformanceVerificationPlan(assumptions=_make_assumptions(commit_sha="2222bbbb"))

        assert compute_reproducibility_fingerprint(plan_a) == compute_reproducibility_fingerprint(
            plan_a_copy
        )
        assert compute_reproducibility_fingerprint(plan_a) != compute_reproducibility_fingerprint(
            plan_b
        )

    def test_full_harness_and_independent_gate_evidence(self) -> None:
        plan = PerformanceVerificationPlan(
            assumptions=_make_assumptions(),
            load_budget=LatencyThroughputBudget(
                max_p50_latency_ms=100.0,
                max_p95_latency_ms=200.0,
                max_p99_latency_ms=300.0,
                min_throughput_rps=10.0,
            ),
            resource_budget=ResourceLimitBudget(max_peak_memory_kb=50_000.0),
            database_budget=DatabaseQueryBudget(max_query_count=10, max_single_query_ms=50.0),
            frontend_budget=FrontendPerformanceBudget(max_ttfb_ms=200.0, max_bundle_size_kb=500.0),
            concurrency_budget=ConcurrencyBackpressureBudget(
                concurrency_levels=[1, 2],
                max_error_rate=0.0,
            ),
        )
        harness = PerformanceVerificationHarness()
        report = harness.verify(
            plan=plan,
            workloads={"api_crud": lambda: 1 + 1},
            load_iterations=10,
            resource_operation=lambda: [0] * 10,
            resource_iterations=5,
            db_records=[
                DatabaseQueryRecord(
                    sql="SELECT 1",
                    normalized_sql="SELECT ?",
                    duration_ms=0.5,
                    full_table_scan=False,
                )
            ],
            frontend_samples=[
                FrontendMetricsSample(
                    route="/",
                    ttfb_ms=12.0,
                    bundle_size_kb=45.0,
                    asset_count=3,
                )
            ],
            concurrency_operation=lambda: 1 + 1,
            concurrency_requests_per_level=6,
        )
        assert report.passed is True
        assert report.failed_gates == []
        assert report.commit_sha == "abc1234def"
        assert report.build_id == "build-2026-04-01"
        assert "instructor-data-models" in report.reused_capabilities

        evidence = to_independent_gate_evidence(report)
        assert "performance_and_load_tests" in evidence
        assert evidence["performance_and_load_tests"].passed is True
        assert "abc1234def" in evidence["performance_and_load_tests"].evidence_summary


class TestControlPlanePerformanceAPI:
    def setup_method(self) -> None:
        reset_performance_verification_registry()
        self.client = TestClient(control_plane_app)

    def test_l3_capabilities_and_full_api_lifecycle(self) -> None:
        caps_resp = self.client.get("/api/v1/testing/performance/capabilities/l3")
        assert caps_resp.status_code == 200
        assert set(caps_resp.json().keys()) == set(L3_VERIFIED_CAPABILITIES.keys())

        plan_payload = {
            "assumptions": {
                "project_slug": "vaultflow-api",
                "commit_sha": "deadbeef99",
                "build_id": "bld-404",
                "workload_type": "api_read",
                "expected_rps": 100.0,
                "peak_concurrent_users": 20,
                "dataset_size_rows": 1000,
                "payload_size_bytes": 256,
            },
            "load_budget": {
                "max_p50_latency_ms": 100.0,
                "max_p95_latency_ms": 200.0,
                "max_p99_latency_ms": 300.0,
                "min_throughput_rps": 5.0,
                "max_error_rate": 0.0,
            },
            "resource_budget": {
                "max_peak_memory_kb": 100000.0,
            },
            "concurrency_budget": {
                "concurrency_levels": [1, 2],
                "max_rejection_rate": 0.25,
                "max_error_rate": 0.0,
            },
            "deterministic_seed": 7,
        }

        val_resp = self.client.post("/api/v1/testing/performance/validate-plan", json=plan_payload)
        assert val_resp.status_code == 200
        assert val_resp.json()["valid"] is True

        eval_resp = self.client.post(
            "/api/v1/testing/performance/evaluate",
            json={
                "plan": plan_payload,
                "load_iterations": 10,
                "load_concurrency": 2,
            },
        )
        assert eval_resp.status_code == 201
        report_data = eval_resp.json()
        assert report_data["passed"] is True
        assert report_data["commit_sha"] == "deadbeef99"
        assert report_data["build_id"] == "bld-404"
        report_id = report_data["report_id"]

        list_resp = self.client.get("/api/v1/testing/performance/reports")
        assert list_resp.status_code == 200
        assert any(r["report_id"] == report_id for r in list_resp.json())

        get_resp = self.client.get(f"/api/v1/testing/performance/reports/{report_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["reproducibility_fingerprint"] == report_data[
            "reproducibility_fingerprint"
        ]

        gate_resp = self.client.get(
            f"/api/v1/testing/performance/reports/{report_id}/gate-evidence"
        )
        assert gate_resp.status_code == 200
        assert gate_resp.json()["performance_and_load_tests"]["passed"] is True
