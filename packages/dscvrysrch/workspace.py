"""Shared workspace views for DscvrySrch investigations and review (PR 1.15)."""

from __future__ import annotations

from typing import Any

from packages.dscvrysrch.evidence_ledger import EvidenceLedgerStore
from packages.dscvrysrch.experiments import ExperimentRegistryStore
from packages.dscvrysrch.registries import ProblemQuestionHypothesisStore
from packages.dscvrysrch.sources import SourceRegistry


def _to_dict(item: Any) -> dict[str, Any]:
    if hasattr(item, "model_dump"):
        return item.model_dump(mode="json")  # type: ignore[no-any-return]
    if isinstance(item, dict):
        return item
    return {"value": str(item)}


class WorkspaceService:
    """Shared service logic for workspace investigation and review views."""

    def __init__(
        self,
        source_registry: SourceRegistry,
        evidence_ledger_store: EvidenceLedgerStore,
        registries_store: ProblemQuestionHypothesisStore,
        experiment_store: ExperimentRegistryStore,
    ) -> None:
        self.source_registry = source_registry
        self.evidence_ledger_store = evidence_ledger_store
        self.registries_store = registries_store
        self.experiment_store = experiment_store

    def get_investigation_view(self, tenant_id: str | None = None) -> dict[str, Any]:
        """Return a consolidated investigation view across core discovery entities."""
        sources = [_to_dict(s) for s in self.source_registry.list_sources()]
        claims = [_to_dict(c) for c in self.evidence_ledger_store.list_claims()]
        problems = [_to_dict(p) for p in self.registries_store.list_problems(tenant_id=tenant_id)]
        hypotheses = [
            _to_dict(h) for h in self.registries_store.list_hypotheses(tenant_id=tenant_id)
        ]
        experiments = [
            _to_dict(e) for e in self.experiment_store.list_experiments(tenant_id=tenant_id)
        ]
        return {
            "tenant_id": tenant_id,
            "summary": {
                "sources": len(sources),
                "claims": len(claims),
                "problems": len(problems),
                "hypotheses": len(hypotheses),
                "experiments": len(experiments),
            },
            "sources": sources,
            "claims": claims,
            "problems": problems,
            "hypotheses": hypotheses,
            "experiments": experiments,
        }

    def get_review_view(self, tenant_id: str | None = None) -> dict[str, Any]:
        """Return items pending human or domain-expert review."""
        problems = [_to_dict(p) for p in self.registries_store.list_problems(tenant_id=tenant_id)]
        hypotheses = [
            _to_dict(h) for h in self.registries_store.list_hypotheses(tenant_id=tenant_id)
        ]
        experiments = [
            _to_dict(e) for e in self.experiment_store.list_experiments(tenant_id=tenant_id)
        ]

        candidate_problems = [
            p for p in problems if p.get("status") in ("candidate", "draft", "open", None)
        ]
        pending_hypotheses = [
            h for h in hypotheses if h.get("status") in ("proposed", "candidate", "draft", None)
        ]
        active_experiments = [
            e for e in experiments if e.get("status") in ("planned", "running", "draft", None)
        ]

        return {
            "tenant_id": tenant_id,
            "review_counts": {
                "candidate_problems": len(candidate_problems),
                "pending_hypotheses": len(pending_hypotheses),
                "active_experiments": len(active_experiments),
            },
            "candidate_problems": candidate_problems,
            "pending_hypotheses": pending_hypotheses,
            "active_experiments": active_experiments,
        }
