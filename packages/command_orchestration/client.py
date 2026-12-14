"""Thin unified client for Dashboard, CLI, MCP, and Local Bridge (PR 4.0)."""

from __future__ import annotations

from typing import Any

from packages.command_orchestration.service import CommandOrchestrator, OrchestratedJob
from packages.common_models.rbac import Role


class UnifiedCommandClient:
    """Thin client adapter ensuring CLI, MCP, Dashboard, and Bridge use one service."""

    def __init__(
        self,
        orchestrator: CommandOrchestrator,
        client_source: str,
    ) -> None:
        self.orchestrator = orchestrator
        self.client_source = client_source

    def execute(
        self,
        command_name: str,
        params: dict[str, Any],
        requester: str,
        role: Role,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> OrchestratedJob:
        return self.orchestrator.submit_command(
            command_name=command_name,
            params=params,
            requester=requester,
            role=role,
            client_source=self.client_source,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
        )
