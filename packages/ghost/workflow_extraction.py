"""PR 4.1: Workflow extraction from evidence.

Extracts actors, steps, handoffs, inputs, outputs, systems, and decision points
from evidence items, linking every extracted step to source evidence and
explicit uncertainty.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class EvidenceReference(BaseModel):
    """Link to a specific piece of source evidence."""

    evidence_id: str
    source_id: str
    excerpt: str
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)


class UncertaintyNote(BaseModel):
    """Explicit uncertainty assessment for an extracted workflow element."""

    level: Literal["low", "medium", "high"]
    reason: str
    missing_details: list[str] = Field(default_factory=list)


class Actor(BaseModel):
    """An actor (person, role, or team) involved in the workflow."""

    actor_id: str
    name: str
    role: str | None = None
    evidence_refs: list[EvidenceReference] = Field(default_factory=list)


class SystemRef(BaseModel):
    """A software system, tool, or platform referenced in the workflow."""

    system_id: str
    name: str
    system_type: str | None = None
    evidence_refs: list[EvidenceReference] = Field(default_factory=list)


class DecisionPoint(BaseModel):
    """A branching or approval decision point in the workflow."""

    decision_id: str
    condition: str
    outcomes: list[str] = Field(default_factory=list)
    evidence_refs: list[EvidenceReference] = Field(default_factory=list)
    uncertainty: UncertaintyNote


class ExtractedStep(BaseModel):
    """A workflow step linked to source evidence and uncertainty."""

    step_id: str
    name: str
    actor_ids: list[str] = Field(default_factory=list)
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    system_ids: list[str] = Field(default_factory=list)
    decision_points: list[DecisionPoint] = Field(default_factory=list)
    evidence_refs: list[EvidenceReference]
    uncertainty: UncertaintyNote

    @field_validator("evidence_refs")
    @classmethod
    def _require_evidence_refs(cls, value: list[EvidenceReference]) -> list[EvidenceReference]:
        if not value:
            raise ValueError("ExtractedStep must link to at least one EvidenceReference.")
        return value


class ExtractedHandoff(BaseModel):
    """A handoff between two workflow steps or actors."""

    handoff_id: str
    from_step_id: str
    to_step_id: str
    from_actor_id: str | None = None
    to_actor_id: str | None = None
    artifact: str | None = None
    evidence_refs: list[EvidenceReference] = Field(default_factory=list)
    uncertainty: UncertaintyNote


class WorkflowExtractionResult(BaseModel):
    """Complete workflow extraction output."""

    workflow_name: str
    actors: list[Actor] = Field(default_factory=list)
    systems: list[SystemRef] = Field(default_factory=list)
    steps: list[ExtractedStep] = Field(default_factory=list)
    handoffs: list[ExtractedHandoff] = Field(default_factory=list)
    decision_points: list[DecisionPoint] = Field(default_factory=list)
    unlinked_evidence_ids: list[str] = Field(default_factory=list)


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "unknown"


def _assess_step_uncertainty(
    actor_ids: list[str],
    inputs: list[str],
    outputs: list[str],
    system_ids: list[str],
    confidence: float,
) -> UncertaintyNote:
    missing: list[str] = []
    if not actor_ids:
        missing.append("actor")
    if not inputs:
        missing.append("inputs")
    if not outputs:
        missing.append("outputs")
    if not system_ids:
        missing.append("systems")

    if confidence < 0.5 or len(missing) >= 3:
        level: Literal["low", "medium", "high"] = "high"
        reason = "Limited or low-confidence evidence for step details."
    elif missing or confidence < 0.75:
        level = "medium"
        reason = "Partial workflow details observed; some fields inferred or missing."
    else:
        level = "low"
        reason = "Step details directly supported by evidence."

    return UncertaintyNote(level=level, reason=reason, missing_details=missing)


def extract_workflow_from_evidence(
    workflow_name: str,
    evidence_items: list[dict[str, Any]],
) -> WorkflowExtractionResult:
    """Extract actors, steps, handoffs, inputs, outputs, systems, and decision points.

    Each evidence item is a dict with:
    - evidence_id: str
    - source_id: str
    - text / excerpt: str
    - confidence: float (optional, default 0.8)
    - step: str (optional step name)
    - actor: str | list[str] (optional)
    - inputs: list[str] (optional)
    - outputs: list[str] (optional)
    - systems: list[str] (optional)
    - decision: dict | str (optional)
    - handoff_to: str (optional target step name)
    - handoff_artifact: str (optional)
    """
    actors_by_id: dict[str, Actor] = {}
    systems_by_id: dict[str, SystemRef] = {}
    steps: list[ExtractedStep] = []
    steps_by_name: dict[str, ExtractedStep] = {}
    all_decisions: list[DecisionPoint] = []
    pending_handoffs: list[tuple[ExtractedStep, str, str | None, EvidenceReference]] = []
    unlinked_evidence_ids: list[str] = []

    for idx, item in enumerate(evidence_items, start=1):
        evidence_id = str(item.get("evidence_id") or f"ev-{idx}")
        source_id = str(item.get("source_id") or "unknown-source")
        excerpt = str(item.get("excerpt") or item.get("text") or "").strip()
        confidence = float(item.get("confidence", 0.8))

        ref = EvidenceReference(
            evidence_id=evidence_id,
            source_id=source_id,
            excerpt=excerpt,
            confidence=confidence,
        )

        step_name = item.get("step")
        if not step_name:
            unlinked_evidence_ids.append(evidence_id)
            continue

        step_name_str = str(step_name).strip()
        step_id = f"step_{_slugify(step_name_str)}"

        raw_actors = item.get("actor") or item.get("actors") or []
        if isinstance(raw_actors, str):
            raw_actors = [raw_actors]
        actor_ids: list[str] = []
        for raw_actor in raw_actors:
            actor_name = str(raw_actor).strip()
            if not actor_name:
                continue
            actor_id = f"actor_{_slugify(actor_name)}"
            actor_ids.append(actor_id)
            if actor_id not in actors_by_id:
                actors_by_id[actor_id] = Actor(
                    actor_id=actor_id,
                    name=actor_name,
                    evidence_refs=[ref],
                )
            else:
                actors_by_id[actor_id].evidence_refs.append(ref)

        raw_systems = item.get("systems") or item.get("system") or []
        if isinstance(raw_systems, str):
            raw_systems = [raw_systems]
        system_ids: list[str] = []
        for raw_sys in raw_systems:
            sys_name = str(raw_sys).strip()
            if not sys_name:
                continue
            sys_id = f"sys_{_slugify(sys_name)}"
            system_ids.append(sys_id)
            if sys_id not in systems_by_id:
                systems_by_id[sys_id] = SystemRef(
                    system_id=sys_id,
                    name=sys_name,
                    evidence_refs=[ref],
                )
            else:
                systems_by_id[sys_id].evidence_refs.append(ref)

        inputs = [str(x).strip() for x in (item.get("inputs") or []) if str(x).strip()]
        outputs = [str(x).strip() for x in (item.get("outputs") or []) if str(x).strip()]

        step_decisions: list[DecisionPoint] = []
        raw_decision = item.get("decision")
        if raw_decision:
            if isinstance(raw_decision, dict):
                cond = str(raw_decision.get("condition") or "Unspecified condition")
                outcomes = [str(o) for o in (raw_decision.get("outcomes") or [])]
            else:
                cond = str(raw_decision)
                outcomes = []
            dec_uncertainty = UncertaintyNote(
                level="low" if outcomes else "medium",
                reason="Decision outcomes explicitly stated."
                if outcomes
                else "Decision outcomes not fully enumerated.",
                missing_details=[] if outcomes else ["outcomes"],
            )
            dp = DecisionPoint(
                decision_id=f"dec_{_slugify(step_name_str)}_{len(all_decisions) + 1}",
                condition=cond,
                outcomes=outcomes,
                evidence_refs=[ref],
                uncertainty=dec_uncertainty,
            )
            step_decisions.append(dp)
            all_decisions.append(dp)

        uncertainty = _assess_step_uncertainty(
            actor_ids=actor_ids,
            inputs=inputs,
            outputs=outputs,
            system_ids=system_ids,
            confidence=confidence,
        )

        extracted_step = ExtractedStep(
            step_id=step_id,
            name=step_name_str,
            actor_ids=actor_ids,
            inputs=inputs,
            outputs=outputs,
            system_ids=system_ids,
            decision_points=step_decisions,
            evidence_refs=[ref],
            uncertainty=uncertainty,
        )
        steps.append(extracted_step)
        steps_by_name[step_name_str.lower()] = extracted_step

        handoff_to = item.get("handoff_to")
        if handoff_to:
            pending_handoffs.append(
                (
                    extracted_step,
                    str(handoff_to).strip(),
                    item.get("handoff_artifact"),
                    ref,
                )
            )

    handoffs: list[ExtractedHandoff] = []
    for idx, (from_step, target_name, artifact, ref) in enumerate(pending_handoffs, start=1):
        to_step = steps_by_name.get(target_name.lower())
        to_step_id = to_step.step_id if to_step else f"step_{_slugify(target_name)}"
        to_actor_id = to_step.actor_ids[0] if (to_step and to_step.actor_ids) else None
        from_actor_id = from_step.actor_ids[0] if from_step.actor_ids else None
        missing_handoff: list[str] = []
        if not to_step:
            missing_handoff.append("target_step_evidence")
        if not artifact:
            missing_handoff.append("artifact")

        handoff_uncertainty = UncertaintyNote(
            level="medium" if missing_handoff else "low",
            reason="Handoff target or artifact inferred."
            if missing_handoff
            else "Handoff directly evidenced.",
            missing_details=missing_handoff,
        )
        handoffs.append(
            ExtractedHandoff(
                handoff_id=f"handoff_{idx}",
                from_step_id=from_step.step_id,
                to_step_id=to_step_id,
                from_actor_id=from_actor_id,
                to_actor_id=to_actor_id,
                artifact=str(artifact).strip() if artifact else None,
                evidence_refs=[ref],
                uncertainty=handoff_uncertainty,
            )
        )

    return WorkflowExtractionResult(
        workflow_name=workflow_name,
        actors=list(actors_by_id.values()),
        systems=list(systems_by_id.values()),
        steps=steps,
        handoffs=handoffs,
        decision_points=all_decisions,
        unlinked_evidence_ids=unlinked_evidence_ids,
    )
