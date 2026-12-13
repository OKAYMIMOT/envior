"""Budget enforcement for per-task, project, and global limits with safe stop behavior."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Optional


class BudgetScope(str, Enum):
    """Scope at which a budget limit or usage record applies."""

    TASK = "task"
    PROJECT = "project"
    GLOBAL = "global"


@dataclass(frozen=True)
class BudgetLimit:
    """Configured resource limits for a budget scope."""

    max_spend_usd: Optional[float] = None
    max_tokens: Optional[int] = None
    max_requests: Optional[int] = None


@dataclass
class BudgetUsage:
    """Accumulated resource usage for a budget scope."""

    spend_usd: float = 0.0
    tokens: int = 0
    requests: int = 0


@dataclass(frozen=True)
class BudgetDecision:
    """Result of a budget check or usage recording."""

    allowed: bool
    safe_stop: bool
    violated_scope: Optional[BudgetScope] = None
    reason: str = "within budget"


class BudgetEnforcer:
    """Enforces per-task, project, and global budget limits with safe stop behavior."""

    def __init__(self, global_limit: Optional[BudgetLimit] = None) -> None:
        self._global_limit: Optional[BudgetLimit] = global_limit
        self._project_limits: Dict[str, BudgetLimit] = {}
        self._task_limits: Dict[str, BudgetLimit] = {}

        self._global_usage = BudgetUsage()
        self._project_usage: Dict[str, BudgetUsage] = {}
        self._task_usage: Dict[str, BudgetUsage] = {}

    def set_limit(
        self,
        scope: BudgetScope,
        limit: BudgetLimit,
        scope_id: Optional[str] = None,
    ) -> None:
        """Set or update the budget limit for a given scope."""
        if scope == BudgetScope.GLOBAL:
            self._global_limit = limit
            return
        if not scope_id:
            raise ValueError(f"scope_id is required for {scope.value} scope")
        if scope == BudgetScope.PROJECT:
            self._project_limits[scope_id] = limit
        elif scope == BudgetScope.TASK:
            self._task_limits[scope_id] = limit

    def get_usage(
        self,
        scope: BudgetScope,
        scope_id: Optional[str] = None,
    ) -> BudgetUsage:
        """Return current usage for a given scope."""
        if scope == BudgetScope.GLOBAL:
            return self._global_usage
        if not scope_id:
            raise ValueError(f"scope_id is required for {scope.value} scope")
        if scope == BudgetScope.PROJECT:
            return self._project_usage.setdefault(scope_id, BudgetUsage())
        return self._task_usage.setdefault(scope_id, BudgetUsage())

    def reset_scope(
        self,
        scope: BudgetScope,
        scope_id: Optional[str] = None,
    ) -> None:
        """Reset accumulated usage for a given scope."""
        if scope == BudgetScope.GLOBAL:
            self._global_usage = BudgetUsage()
            return
        if not scope_id:
            raise ValueError(f"scope_id is required for {scope.value} scope")
        if scope == BudgetScope.PROJECT:
            self._project_usage[scope_id] = BudgetUsage()
        elif scope == BudgetScope.TASK:
            self._task_usage[scope_id] = BudgetUsage()

    def _check_single_scope(
        self,
        scope: BudgetScope,
        limit: Optional[BudgetLimit],
        usage: BudgetUsage,
        delta_spend_usd: float,
        delta_tokens: int,
        delta_requests: int,
    ) -> Optional[BudgetDecision]:
        if limit is None:
            return None

        if (
            limit.max_spend_usd is not None
            and usage.spend_usd + delta_spend_usd > limit.max_spend_usd
        ):
            return BudgetDecision(
                allowed=False,
                safe_stop=True,
                violated_scope=scope,
                reason=f"{scope.value} spend limit exceeded",
            )
        if (
            limit.max_tokens is not None
            and usage.tokens + delta_tokens > limit.max_tokens
        ):
            return BudgetDecision(
                allowed=False,
                safe_stop=True,
                violated_scope=scope,
                reason=f"{scope.value} token limit exceeded",
            )
        if (
            limit.max_requests is not None
            and usage.requests + delta_requests > limit.max_requests
        ):
            return BudgetDecision(
                allowed=False,
                safe_stop=True,
                violated_scope=scope,
                reason=f"{scope.value} request limit exceeded",
            )
        return None

    def check_budget(
        self,
        task_id: str,
        project_id: str,
        estimated_spend_usd: float = 0.0,
        estimated_tokens: int = 0,
        estimated_requests: int = 1,
    ) -> BudgetDecision:
        """Check whether an operation fits within task, project, and global limits."""
        checks = (
            (
                BudgetScope.TASK,
                self._task_limits.get(task_id),
                self.get_usage(BudgetScope.TASK, task_id),
            ),
            (
                BudgetScope.PROJECT,
                self._project_limits.get(project_id),
                self.get_usage(BudgetScope.PROJECT, project_id),
            ),
            (
                BudgetScope.GLOBAL,
                self._global_limit,
                self._global_usage,
            ),
        )
        for scope, limit, usage in checks:
            violation = self._check_single_scope(
                scope=scope,
                limit=limit,
                usage=usage,
                delta_spend_usd=estimated_spend_usd,
                delta_tokens=estimated_tokens,
                delta_requests=estimated_requests,
            )
            if violation is not None:
                return violation
        return BudgetDecision(allowed=True, safe_stop=False)

    def record_usage(
        self,
        task_id: str,
        project_id: str,
        spend_usd: float = 0.0,
        tokens: int = 0,
        requests: int = 1,
    ) -> BudgetDecision:
        """Record actual usage and return whether any budget limit was exceeded."""
        task_usage = self.get_usage(BudgetScope.TASK, task_id)
        project_usage = self.get_usage(BudgetScope.PROJECT, project_id)

        for usage in (task_usage, project_usage, self._global_usage):
            usage.spend_usd += spend_usd
            usage.tokens += tokens
            usage.requests += requests

        return self.check_budget(
            task_id=task_id,
            project_id=project_id,
            estimated_spend_usd=0.0,
            estimated_tokens=0,
            estimated_requests=0,
        )
