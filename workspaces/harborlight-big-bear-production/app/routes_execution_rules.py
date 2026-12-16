"""API routes for PR 1.25 — Mandatory execution rules & PR compliance governance."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.execution_rules import (
    ExecutionRule,
    PRComplianceEvaluationRequest,
    PRComplianceReport,
    execution_rules_service,
)

router = APIRouter(prefix="/api/v1/execution-rules", tags=["execution-rules"])


@router.get("", response_model=list[ExecutionRule])
def list_execution_rules() -> list[ExecutionRule]:
    return execution_rules_service.list_rules()


@router.post("/evaluate", response_model=PRComplianceReport)
def evaluate_pr_compliance(req: PRComplianceEvaluationRequest) -> PRComplianceReport:
    return execution_rules_service.evaluate_pr(req)


@router.get("/evaluations", response_model=list[PRComplianceReport])
def list_evaluations() -> list[PRComplianceReport]:
    return execution_rules_service.list_evaluations()


@router.get("/evaluations/{evaluation_id}", response_model=PRComplianceReport)
def get_evaluation(evaluation_id: str) -> PRComplianceReport:
    report = execution_rules_service.get_evaluation(evaluation_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    return report
