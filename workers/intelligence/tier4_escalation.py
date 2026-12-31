"""PR-V3-02: Tier-4 Allowlisted Gemini Escalation with Secret Redaction & Budgets.

Enforces ENVIOR's mandatory model policy:
  - Planning / Architecture: `gemini-neon-low` ONLY
  - Task Execution / Coding / Repair: `gemini-hydrogen-low` ONLY
  - Automatic secret redaction before any prompt leaves the local host
  - Strict call & USD budget enforcement via RoutingBudget
  - Used ONLY when $0 local Ollama fails bounded repair attempts
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict

from workers.intelligence.model_routing import (
    ALLOWED_PLANNING_MODEL,
    ALLOWED_TASK_MODEL,
    RoutingBudget,
    redact_secrets,
    select_allowed_model,
    validate_remote_model,
)

# Maps ENVIOR policy aliases to live Gemini API model IDs (configurable via env)
_DEFAULT_API_MODEL_MAP: dict[str, str] = {
    ALLOWED_PLANNING_MODEL: os.environ.get("ENVIOR_GEMINI_PLANNING_MODEL", "gemini-2.5-flash"),
    ALLOWED_TASK_MODEL: os.environ.get("ENVIOR_GEMINI_TASK_MODEL", "gemini-2.5-flash"),
}


class EscalationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    escalated: bool
    policy_model: str
    api_model: str = ""
    output: str | None = None
    secrets_redacted: bool = False
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    skipped_reason: str | None = None


RemoteProviderFn = Callable[[str, str], str]


def _default_gemini_rest_call(api_model: str, prompt: str, timeout: int = 90) -> str:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{api_model}:generateContent"
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
    candidates = data.get("candidates") or []
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts") or []
    return "\n".join(str(p.get("text", "")) for p in parts if isinstance(p, dict)).strip()


class Tier4EscalationClient:
    """Policy-enforced Tier-4 escalation client (local-first fallback only)."""

    def __init__(
        self,
        *,
        budget: RoutingBudget | None = None,
        provider_fn: RemoteProviderFn | None = None,
    ) -> None:
        self.budget = budget or RoutingBudget(max_calls=10, max_cost_usd=0.50, max_concurrency=2)
        self._provider_fn = provider_fn

    def escalate(
        self,
        *,
        task_type: str,
        prompt: str,
        explicit_policy_model: str | None = None,
    ) -> EscalationResult:
        """Escalate a redacted prompt to the allowlisted Tier-4 model within budget."""
        policy_model = explicit_policy_model or select_allowed_model(
            task_type, tier="advanced_reasoning"
        )
        # Hard policy enforcement — raises ValueError for any non-allowlisted model
        validate_remote_model(policy_model)

        clean_prompt, was_redacted = redact_secrets(prompt)

        est_cost = 0.01
        if self.budget.calls_used >= self.budget.max_calls:
            return EscalationResult(
                escalated=False,
                policy_model=policy_model,
                secrets_redacted=was_redacted,
                skipped_reason="tier4_call_budget_exceeded",
            )
        if round(self.budget.cost_used_usd + est_cost, 6) > self.budget.max_cost_usd:
            return EscalationResult(
                escalated=False,
                policy_model=policy_model,
                secrets_redacted=was_redacted,
                skipped_reason="tier4_usd_budget_exceeded",
            )

        api_model = _DEFAULT_API_MODEL_MAP.get(policy_model, "gemini-2.5-flash")
        if self._provider_fn is None and not os.environ.get("GEMINI_API_KEY", "").strip():
            return EscalationResult(
                escalated=False,
                policy_model=policy_model,
                api_model=api_model,
                secrets_redacted=was_redacted,
                skipped_reason="gemini_api_key_not_configured",
            )

        t0 = time.perf_counter()
        try:
            if self._provider_fn is not None:
                raw_out = self._provider_fn(policy_model, clean_prompt)
            else:
                raw_out = _default_gemini_rest_call(api_model, clean_prompt)
        except (urllib.error.URLError, TimeoutError, RuntimeError, OSError) as exc:
            safe_err, _ = redact_secrets(str(exc))
            return EscalationResult(
                escalated=False,
                policy_model=policy_model,
                api_model=api_model,
                secrets_redacted=was_redacted,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                skipped_reason=f"provider_error: {safe_err}",
            )

        self.budget.calls_used += 1
        self.budget.cost_used_usd = round(self.budget.cost_used_usd + est_cost, 6)
        return EscalationResult(
            escalated=True,
            policy_model=policy_model,
            api_model=api_model,
            output=raw_out,
            secrets_redacted=was_redacted,
            estimated_cost_usd=est_cost,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )
