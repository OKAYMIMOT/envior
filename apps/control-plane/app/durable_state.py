"""PR-V3-05A: Durable RDS PostgreSQL / SQLite Subsystem State Store.

Eliminates ephemeral in-memory-only loss for Control Plane subsystems by
persisting JSON snapshots with SHA-256 integrity checks into the canonical
SQLAlchemy database (`control_plane_subsystem_state`), surviving ECS task
restarts and deployments.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import DateTime, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base, SessionLocal, engine, get_db

router = APIRouter(prefix="/api/v1/system", tags=["system-durability"])
DbSession = Annotated[Session, Depends(get_db)]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class ControlPlaneSubsystemState(Base):
    __tablename__ = "control_plane_subsystem_state"

    subsystem_key: Mapped[str] = mapped_column(String(96), primary_key=True)
    state_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


def _ensure_table(db: Session | None = None) -> None:
    bind = db.get_bind() if db is not None else engine
    ControlPlaneSubsystemState.__table__.create(bind=bind, checkfirst=True)


def save_subsystem_snapshot(
    subsystem_key: str,
    payload: dict[str, Any],
    *,
    db: Session | None = None,
) -> dict[str, Any]:
    """Durably upsert a subsystem JSON snapshot with SHA-256 checksum."""
    encoded = json.dumps(payload, sort_keys=True, default=str)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    now = _utcnow()
    owns_session = db is None
    sess = db if db is not None else SessionLocal()
    try:
        _ensure_table(sess)
        rec = sess.get(ControlPlaneSubsystemState, subsystem_key)
        if rec is None:
            rec = ControlPlaneSubsystemState(
                subsystem_key=subsystem_key,
                state_json=encoded,
                sha256=digest,
                updated_at=now,
            )
            sess.add(rec)
        else:
            rec.state_json = encoded
            rec.sha256 = digest
            rec.updated_at = now
        sess.commit()
        return {
            "subsystem_key": subsystem_key,
            "sha256": digest,
            "bytes": len(encoded),
            "updated_at": now.isoformat(),
        }
    finally:
        if owns_session:
            sess.close()


def load_subsystem_snapshot(
    subsystem_key: str,
    *,
    db: Session | None = None,
) -> dict[str, Any] | None:
    """Load a persisted subsystem snapshot and verify its SHA-256 integrity."""
    owns_session = db is None
    sess = db if db is not None else SessionLocal()
    try:
        _ensure_table(sess)
        rec = sess.get(ControlPlaneSubsystemState, subsystem_key)
        if rec is None:
            return None
        actual_sha = hashlib.sha256(rec.state_json.encode("utf-8")).hexdigest()
        if actual_sha != rec.sha256:
            return None
        parsed = json.loads(rec.state_json)
        return parsed if isinstance(parsed, dict) else None
    finally:
        if owns_session:
            sess.close()


def delete_subsystem_snapshot(subsystem_key: str, *, db: Session | None = None) -> None:
    """Remove a persisted subsystem snapshot (used in isolated test resets)."""
    owns_session = db is None
    sess = db if db is not None else SessionLocal()
    try:
        _ensure_table(sess)
        rec = sess.get(ControlPlaneSubsystemState, subsystem_key)
        if rec is not None:
            sess.delete(rec)
            sess.commit()
    finally:
        if owns_session:
            sess.close()


@router.get("/durability-status")
def get_system_durability_status(db: DbSession) -> dict[str, Any]:
    """Report all Control Plane subsystems durably persisted in RDS/SQLite with SHA-256 checks."""
    _ensure_table(db)
    rows = list(
        db.scalars(
            select(ControlPlaneSubsystemState).order_by(
                ControlPlaneSubsystemState.subsystem_key.asc()
            )
        )
    )
    items: list[dict[str, Any]] = []
    all_valid = True
    for r in rows:
        recomputed = hashlib.sha256(r.state_json.encode("utf-8")).hexdigest()
        valid = recomputed == r.sha256
        if not valid:
            all_valid = False
        items.append(
            {
                "subsystem_key": r.subsystem_key,
                "sha256": r.sha256,
                "integrity_valid": valid,
                "bytes": len(r.state_json),
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
        )
    return {
        "status": "ok" if all_valid else "degraded",
        "backend": str(db.get_bind().dialect.name),
        "persisted_subsystems_count": len(items),
        "all_checksums_valid": all_valid,
        "subsystems": items,
    }
