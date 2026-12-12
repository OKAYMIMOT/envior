"""Problem, research question, and hypothesis registries (PR 1.10)."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from enum import StrEnum

from pydantic import BaseModel, Field


class ProblemStatus(StrEnum):
    CANDIDATE = "candidate"
    INVESTIGATED = "investigated"
    VALIDATED = "validated"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class QuestionStatus(StrEnum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    ANSWERED = "answered"
    INCONCLUSIVE = "inconclusive"
    RETIRED = "retired"


class HypothesisStatus(StrEnum):
    PROPOSED = "proposed"
    TESTING = "testing"
    SUPPORTED = "supported"
    REFUTED = "refuted"
    INCONCLUSIVE = "inconclusive"
    SUPERSEDED = "superseded"


_PROBLEM_TRANSITIONS: dict[ProblemStatus, set[ProblemStatus]] = {
    ProblemStatus.CANDIDATE: {
        ProblemStatus.INVESTIGATED,
        ProblemStatus.VALIDATED,
        ProblemStatus.REJECTED,
        ProblemStatus.SUPERSEDED,
    },
    ProblemStatus.INVESTIGATED: {
        ProblemStatus.VALIDATED,
        ProblemStatus.REJECTED,
        ProblemStatus.SUPERSEDED,
    },
    ProblemStatus.VALIDATED: {ProblemStatus.SUPERSEDED, ProblemStatus.REJECTED},
    ProblemStatus.REJECTED: {ProblemStatus.INVESTIGATED, ProblemStatus.SUPERSEDED},
    ProblemStatus.SUPERSEDED: set(),
}

_QUESTION_TRANSITIONS: dict[QuestionStatus, set[QuestionStatus]] = {
    QuestionStatus.OPEN: {
        QuestionStatus.INVESTIGATING,
        QuestionStatus.ANSWERED,
        QuestionStatus.INCONCLUSIVE,
        QuestionStatus.RETIRED,
    },
    QuestionStatus.INVESTIGATING: {
        QuestionStatus.ANSWERED,
        QuestionStatus.INCONCLUSIVE,
        QuestionStatus.RETIRED,
    },
    QuestionStatus.ANSWERED: {QuestionStatus.RETIRED},
    QuestionStatus.INCONCLUSIVE: {QuestionStatus.INVESTIGATING, QuestionStatus.RETIRED},
    QuestionStatus.RETIRED: set(),
}

_HYPOTHESIS_TRANSITIONS: dict[HypothesisStatus, set[HypothesisStatus]] = {
    HypothesisStatus.PROPOSED: {
        HypothesisStatus.TESTING,
        HypothesisStatus.SUPPORTED,
        HypothesisStatus.REFUTED,
        HypothesisStatus.INCONCLUSIVE,
        HypothesisStatus.SUPERSEDED,
    },
    HypothesisStatus.TESTING: {
        HypothesisStatus.SUPPORTED,
        HypothesisStatus.REFUTED,
        HypothesisStatus.INCONCLUSIVE,
        HypothesisStatus.SUPERSEDED,
    },
    HypothesisStatus.SUPPORTED: {HypothesisStatus.SUPERSEDED, HypothesisStatus.REFUTED},
    HypothesisStatus.REFUTED: {HypothesisStatus.TESTING, HypothesisStatus.SUPERSEDED},
    HypothesisStatus.INCONCLUSIVE: {HypothesisStatus.TESTING, HypothesisStatus.SUPERSEDED},
    HypothesisStatus.SUPERSEDED: set(),
}


class RegistryNotFoundError(KeyError):
    """Raised when a problem, question, or hypothesis is not found."""


class InvalidTransitionError(ValueError):
    """Raised when a lifecycle state transition is not permitted."""


class AuditEntry(BaseModel):
    timestamp: datetime
    actor: str
    action: str
    from_state: str | None = None
    to_state: str
    reason: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class ProblemRecord(BaseModel):
    problem_id: str
    tenant_id: str
    title: str
    statement: str
    status: ProblemStatus = ProblemStatus.CANDIDATE
    scope: str = ""
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    audit_trail: list[AuditEntry] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ResearchQuestionRecord(BaseModel):
    question_id: str
    tenant_id: str
    problem_id: str
    question: str
    status: QuestionStatus = QuestionStatus.OPEN
    scope: str = ""
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    audit_trail: list[AuditEntry] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class HypothesisRecord(BaseModel):
    hypothesis_id: str
    tenant_id: str
    question_id: str
    problem_id: str
    statement: str
    is_alternative: bool = False
    parent_hypothesis_id: str | None = None
    status: HypothesisStatus = HypothesisStatus.PROPOSED
    prediction: str = ""
    assumptions: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    audit_trail: list[AuditEntry] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _merge_evidence(existing: list[str], new_refs: list[str] | None) -> list[str]:
    if not new_refs:
        return existing
    merged = list(existing)
    for ref in new_refs:
        if ref not in merged:
            merged.append(ref)
    return merged


class ProblemQuestionHypothesisStore:
    """Thread-safe registry for problems, research questions, hypotheses, and alternatives."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._problems: dict[str, ProblemRecord] = {}
        self._questions: dict[str, ResearchQuestionRecord] = {}
        self._hypotheses: dict[str, HypothesisRecord] = {}

    def create_problem(
        self,
        *,
        tenant_id: str,
        title: str,
        statement: str,
        actor: str = "system",
        scope: str = "",
        assumptions: list[str] | None = None,
        unknowns: list[str] | None = None,
        evidence_refs: list[str] | None = None,
    ) -> ProblemRecord:
        now = _now()
        refs = list(evidence_refs or [])
        record = ProblemRecord(
            problem_id=f"prob-{uuid.uuid4().hex[:12]}",
            tenant_id=tenant_id,
            title=title,
            statement=statement,
            status=ProblemStatus.CANDIDATE,
            scope=scope,
            assumptions=list(assumptions or []),
            unknowns=list(unknowns or []),
            evidence_refs=refs,
            audit_trail=[
                AuditEntry(
                    timestamp=now,
                    actor=actor,
                    action="created",
                    from_state=None,
                    to_state=ProblemStatus.CANDIDATE.value,
                    reason="Initial problem candidate registration",
                    evidence_refs=refs,
                )
            ],
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._problems[record.problem_id] = record
        return record

    def get_problem(self, problem_id: str) -> ProblemRecord:
        with self._lock:
            record = self._problems.get(problem_id)
        if record is None:
            raise RegistryNotFoundError(f"Problem '{problem_id}' not found")
        return record

    def list_problems(
        self,
        *,
        tenant_id: str | None = None,
        status: ProblemStatus | None = None,
    ) -> list[ProblemRecord]:
        with self._lock:
            items = list(self._problems.values())
        if tenant_id is not None:
            items = [p for p in items if p.tenant_id == tenant_id]
        if status is not None:
            items = [p for p in items if p.status == status]
        return items

    def transition_problem(
        self,
        problem_id: str,
        *,
        to_status: ProblemStatus,
        actor: str,
        reason: str = "",
        evidence_refs: list[str] | None = None,
    ) -> ProblemRecord:
        with self._lock:
            record = self._problems.get(problem_id)
            if record is None:
                raise RegistryNotFoundError(f"Problem '{problem_id}' not found")
            allowed = _PROBLEM_TRANSITIONS[record.status]
            if to_status not in allowed:
                raise InvalidTransitionError(
                    f"Cannot transition problem from '{record.status}' to '{to_status}'"
                )
            now = _now()
            refs = list(evidence_refs or [])
            updated = record.model_copy(
                update={
                    "status": to_status,
                    "evidence_refs": _merge_evidence(record.evidence_refs, refs),
                    "audit_trail": [
                        *record.audit_trail,
                        AuditEntry(
                            timestamp=now,
                            actor=actor,
                            action="transition",
                            from_state=record.status.value,
                            to_state=to_status.value,
                            reason=reason,
                            evidence_refs=refs,
                        ),
                    ],
                    "updated_at": now,
                }
            )
            self._problems[problem_id] = updated
            return updated

    def create_question(
        self,
        *,
        tenant_id: str,
        problem_id: str,
        question: str,
        actor: str = "system",
        scope: str = "",
        assumptions: list[str] | None = None,
        unknowns: list[str] | None = None,
        evidence_refs: list[str] | None = None,
    ) -> ResearchQuestionRecord:
        now = _now()
        refs = list(evidence_refs or [])
        with self._lock:
            if problem_id not in self._problems:
                raise RegistryNotFoundError(f"Problem '{problem_id}' not found")
            record = ResearchQuestionRecord(
                question_id=f"rq-{uuid.uuid4().hex[:12]}",
                tenant_id=tenant_id,
                problem_id=problem_id,
                question=question,
                status=QuestionStatus.OPEN,
                scope=scope,
                assumptions=list(assumptions or []),
                unknowns=list(unknowns or []),
                evidence_refs=refs,
                audit_trail=[
                    AuditEntry(
                        timestamp=now,
                        actor=actor,
                        action="created",
                        from_state=None,
                        to_state=QuestionStatus.OPEN.value,
                        reason="Initial research question registration",
                        evidence_refs=refs,
                    )
                ],
                created_at=now,
                updated_at=now,
            )
            self._questions[record.question_id] = record
        return record

    def get_question(self, question_id: str) -> ResearchQuestionRecord:
        with self._lock:
            record = self._questions.get(question_id)
        if record is None:
            raise RegistryNotFoundError(f"Research question '{question_id}' not found")
        return record

    def list_questions(
        self,
        *,
        tenant_id: str | None = None,
        problem_id: str | None = None,
        status: QuestionStatus | None = None,
    ) -> list[ResearchQuestionRecord]:
        with self._lock:
            items = list(self._questions.values())
        if tenant_id is not None:
            items = [q for q in items if q.tenant_id == tenant_id]
        if problem_id is not None:
            items = [q for q in items if q.problem_id == problem_id]
        if status is not None:
            items = [q for q in items if q.status == status]
        return items

    def transition_question(
        self,
        question_id: str,
        *,
        to_status: QuestionStatus,
        actor: str,
        reason: str = "",
        evidence_refs: list[str] | None = None,
    ) -> ResearchQuestionRecord:
        with self._lock:
            record = self._questions.get(question_id)
            if record is None:
                raise RegistryNotFoundError(f"Research question '{question_id}' not found")
            allowed = _QUESTION_TRANSITIONS[record.status]
            if to_status not in allowed:
                raise InvalidTransitionError(
                    f"Cannot transition question from '{record.status}' to '{to_status}'"
                )
            now = _now()
            refs = list(evidence_refs or [])
            updated = record.model_copy(
                update={
                    "status": to_status,
                    "evidence_refs": _merge_evidence(record.evidence_refs, refs),
                    "audit_trail": [
                        *record.audit_trail,
                        AuditEntry(
                            timestamp=now,
                            actor=actor,
                            action="transition",
                            from_state=record.status.value,
                            to_state=to_status.value,
                            reason=reason,
                            evidence_refs=refs,
                        ),
                    ],
                    "updated_at": now,
                }
            )
            self._questions[question_id] = updated
            return updated

    def create_hypothesis(
        self,
        *,
        tenant_id: str,
        question_id: str,
        statement: str,
        actor: str = "system",
        is_alternative: bool = False,
        parent_hypothesis_id: str | None = None,
        prediction: str = "",
        assumptions: list[str] | None = None,
        unknowns: list[str] | None = None,
        evidence_refs: list[str] | None = None,
    ) -> HypothesisRecord:
        now = _now()
        refs = list(evidence_refs or [])
        with self._lock:
            q = self._questions.get(question_id)
            if q is None:
                raise RegistryNotFoundError(f"Research question '{question_id}' not found")
            if parent_hypothesis_id is not None and parent_hypothesis_id not in self._hypotheses:
                raise RegistryNotFoundError(
                    f"Parent hypothesis '{parent_hypothesis_id}' not found"
                )
            record = HypothesisRecord(
                hypothesis_id=f"hyp-{uuid.uuid4().hex[:12]}",
                tenant_id=tenant_id,
                question_id=question_id,
                problem_id=q.problem_id,
                statement=statement,
                is_alternative=is_alternative,
                parent_hypothesis_id=parent_hypothesis_id,
                status=HypothesisStatus.PROPOSED,
                prediction=prediction,
                assumptions=list(assumptions or []),
                unknowns=list(unknowns or []),
                evidence_refs=refs,
                audit_trail=[
                    AuditEntry(
                        timestamp=now,
                        actor=actor,
                        action="created",
                        from_state=None,
                        to_state=HypothesisStatus.PROPOSED.value,
                        reason="Initial hypothesis registration",
                        evidence_refs=refs,
                    )
                ],
                created_at=now,
                updated_at=now,
            )
            self._hypotheses[record.hypothesis_id] = record
        return record

    def get_hypothesis(self, hypothesis_id: str) -> HypothesisRecord:
        with self._lock:
            record = self._hypotheses.get(hypothesis_id)
        if record is None:
            raise RegistryNotFoundError(f"Hypothesis '{hypothesis_id}' not found")
        return record

    def list_hypotheses(
        self,
        *,
        tenant_id: str | None = None,
        question_id: str | None = None,
        problem_id: str | None = None,
        is_alternative: bool | None = None,
        status: HypothesisStatus | None = None,
    ) -> list[HypothesisRecord]:
        with self._lock:
            items = list(self._hypotheses.values())
        if tenant_id is not None:
            items = [h for h in items if h.tenant_id == tenant_id]
        if question_id is not None:
            items = [h for h in items if h.question_id == question_id]
        if problem_id is not None:
            items = [h for h in items if h.problem_id == problem_id]
        if is_alternative is not None:
            items = [h for h in items if h.is_alternative == is_alternative]
        if status is not None:
            items = [h for h in items if h.status == status]
        return items

    def transition_hypothesis(
        self,
        hypothesis_id: str,
        *,
        to_status: HypothesisStatus,
        actor: str,
        reason: str = "",
        evidence_refs: list[str] | None = None,
    ) -> HypothesisRecord:
        with self._lock:
            record = self._hypotheses.get(hypothesis_id)
            if record is None:
                raise RegistryNotFoundError(f"Hypothesis '{hypothesis_id}' not found")
            allowed = _HYPOTHESIS_TRANSITIONS[record.status]
            if to_status not in allowed:
                raise InvalidTransitionError(
                    f"Cannot transition hypothesis from '{record.status}' to '{to_status}'"
                )
            now = _now()
            refs = list(evidence_refs or [])
            updated = record.model_copy(
                update={
                    "status": to_status,
                    "evidence_refs": _merge_evidence(record.evidence_refs, refs),
                    "audit_trail": [
                        *record.audit_trail,
                        AuditEntry(
                            timestamp=now,
                            actor=actor,
                            action="transition",
                            from_state=record.status.value,
                            to_state=to_status.value,
                            reason=reason,
                            evidence_refs=refs,
                        ),
                    ],
                    "updated_at": now,
                }
            )
            self._hypotheses[hypothesis_id] = updated
            return updated
