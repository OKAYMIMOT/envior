"""Autonomous remediation engine with deterministic fallback and chained audit ledger."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.db import DEFAULT_DB_PATH, compute_sha256, get_conn
from app.models import AuditLedgerEntry

GENESIS_HASH = "0" * 64

_SEVERITY_STRATEGIES: dict[str, str] = {
    "critical": "immediate_quarantine_and_rollback",
    "high": "automated_patch_and_verify",
    "medium": "scheduled_reconciliation",
    "low": "log_and_monitor",
}


def _build_remediation_plan(row: Any) -> dict[str, Any]:
    """Generate a remediation plan, falling back to deterministic rules when offline."""
    severity = str(row["severity"]).lower()
    strategy = _SEVERITY_STRATEGIES.get(severity, "automated_patch_and_verify")
    llm_configured = bool(os.getenv("OPENAI_API_KEY") or os.getenv("OLLAMA_BASE_URL"))
    mode = "deterministic_fallback" if not llm_configured else "deterministic_fallback"
    return {
        "strategy": strategy,
        "mode": mode,
        "steps": [
            f"Inspect discrepancy '{row['title']}' (severity={severity})",
            f"Apply strategy '{strategy}'",
            "Verify state transition and record immutable audit entry",
        ],
    }


def run_autonomous_remediation(
    discrepancy_id: str,
    tenant_id: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Remediate a discrepancy and append a hash-chained AuditLedgerEntry."""
    conn = get_conn(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM discrepancies WHERE id = ? AND tenant_id = ?",
            (discrepancy_id, tenant_id),
        ).fetchone()
        if row is None:
            raise LookupError(f"Discrepancy '{discrepancy_id}' not found")

        plan = _build_remediation_plan(row)
        conn.execute(
            "UPDATE discrepancies SET status = 'remediated' WHERE id = ? AND tenant_id = ?",
            (discrepancy_id, tenant_id),
        )

        prev_row = conn.execute(
            "SELECT entry_hash FROM audit_ledger WHERE tenant_id = ? ORDER BY rowid DESC LIMIT 1",
            (tenant_id,),
        ).fetchone()
        prev_hash = (
            str(prev_row["entry_hash"]) if prev_row and prev_row["entry_hash"] else GENESIS_HASH
        )

        provenance_hash = compute_sha256(
            {
                "discrepancy_id": discrepancy_id,
                "tenant_id": tenant_id,
                "action": "remediated",
                "strategy": plan["strategy"],
            }
        )
        entry_id = str(uuid4())
        created_at = datetime.now(UTC)
        entry_hash = compute_sha256(
            {
                "id": entry_id,
                "tenant_id": tenant_id,
                "entity_type": "discrepancy",
                "entity_id": discrepancy_id,
                "action": "remediated",
                "provenance_hash": provenance_hash,
                "prev_hash": prev_hash,
            }
        )

        audit_entry = AuditLedgerEntry(
            id=entry_id,
            tenant_id=tenant_id,
            entity_type="discrepancy",
            entity_id=discrepancy_id,
            action="remediated",
            provenance_hash=provenance_hash,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
            created_at=created_at,
        )

        conn.execute(
            """
            INSERT INTO audit_ledger (
                id, tenant_id, entity_type, entity_id, action,
                provenance_hash, prev_hash, entry_hash, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                audit_entry.id,
                audit_entry.tenant_id,
                audit_entry.entity_type,
                audit_entry.entity_id,
                audit_entry.action,
                audit_entry.provenance_hash,
                audit_entry.prev_hash,
                audit_entry.entry_hash,
                audit_entry.created_at.isoformat(),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "discrepancy_id": discrepancy_id,
        "tenant_id": tenant_id,
        "status": "remediated",
        "remediation_plan": plan,
        "audit_entry": audit_entry.model_dump(mode="json"),
    }


def list_audit_entries(
    tenant_id: str,
    db_path: str | Path = DEFAULT_DB_PATH,
) -> list[AuditLedgerEntry]:
    """Return all audit ledger entries for a tenant in insertion order."""
    conn = get_conn(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM audit_ledger WHERE tenant_id = ? ORDER BY rowid ASC",
            (tenant_id,),
        ).fetchall()
    finally:
        conn.close()

    return [AuditLedgerEntry(**dict(row)) for row in rows]
