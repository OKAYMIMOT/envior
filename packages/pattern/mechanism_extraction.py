"""Causal mechanism extraction for processes and interventions (PR 5.1)."""

from __future__ import annotations

import re
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from packages.pattern.mechanism import (
    Constraint,
    ConstraintType,
    MechanismRepresentation,
    ProcessStep,
)

_CAUSAL_MARKERS = (
    "produces",
    "causes",
    "leads to",
    "results in",
    "enables",
    "triggers",
    "reduces",
    "increases",
    "prevents",
    "via",
    "through",
    "by",
)

_CONDITION_MARKERS = (
    "when",
    "if",
    "under",
    "provided that",
    "assuming",
    "given",
    "only when",
)

_CONSTRAINT_MARKERS = (
    "constrained by",
    "limited by",
    "subject to",
    "within",
    "without exceeding",
    "unless",
    "must not",
    "cannot",
)


class ExtractedCausalMechanism(BaseModel):
    """Structured causal mechanism explaining how a process/intervention produces an outcome."""

    model_config = ConfigDict(extra="forbid")

    mechanism_id: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    process_or_intervention: str = Field(..., min_length=1)
    actors: list[str] = Field(..., min_length=1)
    inputs: list[str] = Field(..., min_length=1)
    conditions: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    outcome: str = Field(..., min_length=1)
    causal_chain: list[str] = Field(..., min_length=1)
    specificity_score: float = Field(..., ge=0.0, le=1.0)
    is_specific_mechanism: bool = True
    evidence_refs: list[str] = Field(default_factory=list)

    @field_validator("actors", "inputs", "causal_chain")
    @classmethod
    def _validate_non_empty_items(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item and item.strip()]
        if not cleaned:
            raise ValueError("list must contain at least one non-empty item")
        return cleaned

    def to_mechanism_representation(self) -> MechanismRepresentation:
        """Convert to the canonical MechanismRepresentation in packages.pattern.mechanism."""
        steps = [
            ProcessStep(
                step_id=f"step-{idx + 1}",
                name=f"step_{idx + 1}_{self.actors[idx % len(self.actors)]}",
                description=step,
            )
            for idx, step in enumerate(self.causal_chain)
        ]
        constraints = [
            Constraint(
                constraint_id=f"constraint-{idx + 1}",
                name=f"constraint_{idx + 1}",
                constraint_type=ConstraintType.HARD,
                rule=rule,
            )
            for idx, rule in enumerate(self.constraints)
        ]
        return MechanismRepresentation(
            mechanism_id=self.mechanism_id,
            domain=self.domain,
            name=self.process_or_intervention,
            summary=f"{self.process_or_intervention} produces {self.outcome}",
            processes=steps,
            constraints=constraints,
        )


def compute_specificity_score(
    *,
    text: str,
    actors: list[str],
    inputs: list[str],
    conditions: list[str],
    constraints: list[str],
    outcome: str,
) -> float:
    """Score how specific a mechanism is beyond mere topical similarity or keyword overlap."""
    lowered = text.lower()
    score = 0.0
    if actors:
        score += 0.2
    if inputs:
        score += 0.2
    if outcome and outcome.strip():
        score += 0.2
    if conditions:
        score += 0.15
    if constraints:
        score += 0.15
    if any(marker in lowered for marker in _CAUSAL_MARKERS):
        score += 0.1
    return round(min(1.0, score), 4)


class CausalMechanismExtractor:
    """Extracts causal mechanisms (actors, inputs, conditions, constraints, outcome) from descriptions."""

    def extract(
        self,
        *,
        domain: str,
        process_or_intervention: str,
        description: str,
        actors: list[str] | None = None,
        inputs: list[str] | None = None,
        conditions: list[str] | None = None,
        constraints: list[str] | None = None,
        outcome: str | None = None,
        evidence_refs: list[str] | None = None,
        min_specificity: float = 0.5,
    ) -> ExtractedCausalMechanism:
        """Extract a structured causal mechanism and verify it exceeds keyword-overlap specificity."""
        if not description or not description.strip():
            raise ValueError("description must not be empty")

        extracted_actors = actors or self._extract_actors(description)
        extracted_inputs = inputs or self._extract_inputs(description)
        extracted_conditions = (
            conditions
            if conditions is not None
            else self._extract_clauses(description, _CONDITION_MARKERS)
        )
        extracted_constraints = (
            constraints
            if constraints is not None
            else self._extract_clauses(description, _CONSTRAINT_MARKERS)
        )
        extracted_outcome = outcome or self._extract_outcome(description)
        causal_chain = self._extract_causal_chain(description, extracted_outcome)

        specificity = compute_specificity_score(
            text=description,
            actors=extracted_actors,
            inputs=extracted_inputs,
            conditions=extracted_conditions,
            constraints=extracted_constraints,
            outcome=extracted_outcome,
        )
        if specificity < min_specificity:
            raise ValueError(
                f"Mechanism specificity {specificity:.2f} is below threshold {min_specificity:.2f}; "
                "description is too vague or only topical/keyword-level."
            )

        return ExtractedCausalMechanism(
            mechanism_id=f"mech-{uuid4().hex[:12]}",
            domain=domain.strip(),
            process_or_intervention=process_or_intervention.strip(),
            actors=extracted_actors,
            inputs=extracted_inputs,
            conditions=extracted_conditions,
            constraints=extracted_constraints,
            outcome=extracted_outcome,
            causal_chain=causal_chain,
            specificity_score=specificity,
            is_specific_mechanism=specificity >= min_specificity,
            evidence_refs=evidence_refs or [],
        )

    @staticmethod
    def _extract_actors(text: str) -> list[str]:
        match = re.search(
            r"(?:actors?|by|agent|operator|team|system)\s*[:\-]?\s*([A-Za-z0-9_ ,\-]+)", text, re.I
        )
        if match:
            parts = [p.strip() for p in match.group(1).split(",") if p.strip()]
            if parts:
                return parts[:3]
        return ["primary_actor"]

    @staticmethod
    def _extract_inputs(text: str) -> list[str]:
        match = re.search(r"(?:inputs?|using|with|from)\s*[:\-]?\s*([A-Za-z0-9_ ,\-]+)", text, re.I)
        if match:
            parts = [p.strip() for p in match.group(1).split(",") if p.strip()]
            if parts:
                return parts[:3]
        return ["process_input"]

    @staticmethod
    def _extract_clauses(text: str, markers: tuple[str, ...]) -> list[str]:
        clauses: list[str] = []
        for sentence in re.split(r"[.;\n]+", text):
            cleaned = sentence.strip()
            if not cleaned:
                continue
            lowered = cleaned.lower()
            if any(marker in lowered for marker in markers):
                clauses.append(cleaned)
        return clauses

    @staticmethod
    def _extract_outcome(text: str) -> str:
        for marker in (
            "produces",
            "causes",
            "leads to",
            "results in",
            "enables",
            "reduces",
            "increases",
        ):
            pattern = re.compile(rf"{re.escape(marker)}\s+([^.;\n]+)", re.I)
            match = pattern.search(text)
            if match:
                return match.group(1).strip()
        sentences = [s.strip() for s in re.split(r"[.;\n]+", text) if s.strip()]
        return sentences[-1] if sentences else text.strip()

    @staticmethod
    def _extract_causal_chain(text: str, outcome: str) -> list[str]:
        steps = [s.strip() for s in re.split(r"[.;\n]+", text) if s.strip()]
        if not steps:
            return [outcome]
        return steps
