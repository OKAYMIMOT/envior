"""Shared isolated pytest fixtures for Harborlight Big Bear test layers (PR 1.29)."""

from __future__ import annotations

import pytest
from app.test_architecture import (
    TestArchitectureRegistry,
    generate_deterministic_pantry_seed,
)
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture()
def pantry_seed() -> dict:
    """Deterministic fictional pantry seed fixture (zero real PII)."""
    return generate_deterministic_pantry_seed(seed=42)


@pytest.fixture()
def isolated_registry() -> TestArchitectureRegistry:
    """Fresh isolated test architecture registry per test."""
    return TestArchitectureRegistry()


@pytest.fixture()
def isolated_client() -> TestClient:
    """Fresh isolated FastAPI TestClient per test."""
    app = create_app()
    return TestClient(app)
