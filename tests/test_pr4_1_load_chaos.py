"""PR 4.1 tests: Chaos/Load Burst Verification (>= 40 Concurrent Requests)."""

from concurrent.futures import ThreadPoolExecutor
import time

from fastapi.testclient import TestClient

from app.main import app


def _hit_endpoint(path: str) -> tuple[int, float]:
    client = TestClient(app)
    start = time.perf_counter()
    resp = client.get(path, headers={"X-Tenant-ID": "t1"})
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    return resp.status_code, elapsed_ms


def test_40_concurrent_requests_zero_5xx_errors() -> None:
    endpoints = ["/health", "/api/v1/discrepancies"] * 20
    with ThreadPoolExecutor(max_workers=40) as pool:
        results = list(pool.map(_hit_endpoint, endpoints))

    assert len(results) == 40
    statuses = [status for status, _ in results]
    latencies = sorted(ms for _, ms in results)

    assert all(status in (200, 429) for status in statuses), f"Unexpected statuses: {statuses}"
    assert all(status < 500 for status in statuses)

    p95_index = max(0, int(0.95 * len(latencies)) - 1)
    p95_ms = latencies[p95_index]
    assert p95_ms < 2000.0, f"p95 latency too high: {p95_ms:.2f}ms"
