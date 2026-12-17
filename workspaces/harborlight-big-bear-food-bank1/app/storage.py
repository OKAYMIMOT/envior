"""SQLite-backed Food Safety Management store for PR QA-27."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .food_safety_models import (
    AlertSeverity,
    AuditEntry,
    CleaningChecklistCreate,
    CleaningChecklistRecord,
    CorrectiveActionCreate,
    CorrectiveActionRecord,
    DistributionEligibilityResult,
    EquipmentCreate,
    EquipmentRecord,
    EquipmentStatus,
    EquipmentType,
    FoodSafetyAlert,
    FoodSafetyIncidentCreate,
    FoodSafetyIncidentRecord,
    IncidentSeverity,
    InspectionCreate,
    InspectionOutcome,
    InspectionRecord,
    InspectionType,
    QuarantineCreate,
    QuarantineRecord,
    QuarantineRelease,
    RecallCreate,
    RecallRecord,
    TemperatureReadingCreate,
    TemperatureReadingRecord,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class FoodSafetyStore:
    """Persistent SQLite store for food safety operations and audit history."""

    def __init__(self, db_path: str | Path = "food_safety.db") -> None:
        self.db_path = str(db_path)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS equipment (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    equipment_type TEXT NOT NULL,
                    location TEXT NOT NULL,
                    min_temp_f REAL NOT NULL,
                    max_temp_f REAL NOT NULL,
                    inspection_interval_hours INTEGER NOT NULL,
                    procedure_ref TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS temperature_readings (
                    id TEXT PRIMARY KEY,
                    equipment_id TEXT NOT NULL,
                    temperature_f REAL NOT NULL,
                    min_temp_f REAL NOT NULL,
                    max_temp_f REAL NOT NULL,
                    out_of_range INTEGER NOT NULL,
                    recorded_by TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    alert_id TEXT
                );

                CREATE TABLE IF NOT EXISTS corrective_actions (
                    id TEXT PRIMARY KEY,
                    reference_type TEXT NOT NULL,
                    reference_id TEXT NOT NULL,
                    action_taken TEXT NOT NULL,
                    performed_by TEXT NOT NULL,
                    resolved INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS inspections (
                    id TEXT PRIMARY KEY,
                    inspection_type TEXT NOT NULL,
                    inspector TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    lot_id TEXT,
                    location TEXT NOT NULL,
                    temperature_f REAL,
                    schedule_ref TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    alert_id TEXT
                );

                CREATE TABLE IF NOT EXISTS cleaning_checklists (
                    id TEXT PRIMARY KEY,
                    area TEXT NOT NULL,
                    completed_by TEXT NOT NULL,
                    checklist_items TEXT NOT NULL,
                    all_passed INTEGER NOT NULL,
                    schedule_ref TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS incidents (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    description TEXT NOT NULL,
                    reported_by TEXT NOT NULL,
                    affected_lot_ids TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    alert_id TEXT
                );

                CREATE TABLE IF NOT EXISTS quarantines (
                    id TEXT PRIMARY KEY,
                    lot_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    initiated_by TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    released_by TEXT,
                    released_at TEXT,
                    resolution_notes TEXT
                );

                CREATE TABLE IF NOT EXISTS recalls (
                    id TEXT PRIMARY KEY,
                    lot_id TEXT NOT NULL,
                    recall_notice_ref TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    initiated_by TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS alerts (
                    id TEXT PRIMARY KEY,
                    alert_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    message TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    acknowledged INTEGER NOT NULL,
                    acknowledged_by TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id TEXT PRIMARY KEY,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    details TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def _record_audit(
        self,
        conn: sqlite3.Connection,
        actor: str,
        action: str,
        entity_type: str,
        entity_id: str,
        details: dict[str, Any],
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_log (id, actor, action, entity_type, entity_id, details, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _new_id("aud"),
                actor,
                action,
                entity_type,
                entity_id,
                json.dumps(details, default=str),
                _now().isoformat(),
            ),
        )

    def _create_alert(
        self,
        conn: sqlite3.Connection,
        alert_type: str,
        severity: AlertSeverity,
        message: str,
        entity_type: str,
        entity_id: str,
    ) -> str:
        alert_id = _new_id("alt")
        conn.execute(
            """
            INSERT INTO alerts (id, alert_type, severity, message, entity_type, entity_id, acknowledged, acknowledged_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, NULL, ?)
            """,
            (
                alert_id,
                alert_type,
                severity.value,
                message,
                entity_type,
                entity_id,
                _now().isoformat(),
            ),
        )
        return alert_id

    # --- Equipment ---

    def create_equipment(self, payload: EquipmentCreate) -> EquipmentRecord:
        record = EquipmentRecord(
            id=_new_id("eq"),
            name=payload.name,
            equipment_type=payload.equipment_type,
            location=payload.location,
            min_temp_f=payload.min_temp_f,
            max_temp_f=payload.max_temp_f,
            inspection_interval_hours=payload.inspection_interval_hours,
            procedure_ref=payload.procedure_ref,
            status=EquipmentStatus.ACTIVE,
            created_by=payload.created_by,
            created_at=_now(),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO equipment (
                    id, name, equipment_type, location, min_temp_f, max_temp_f,
                    inspection_interval_hours, procedure_ref, status, created_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.name,
                    record.equipment_type.value,
                    record.location,
                    record.min_temp_f,
                    record.max_temp_f,
                    record.inspection_interval_hours,
                    record.procedure_ref,
                    record.status.value,
                    record.created_by,
                    record.created_at.isoformat(),
                ),
            )
            self._record_audit(
                conn,
                actor=payload.created_by,
                action="equipment.created",
                entity_type="equipment",
                entity_id=record.id,
                details={
                    "name": record.name,
                    "equipment_type": record.equipment_type.value,
                    "min_temp_f": record.min_temp_f,
                    "max_temp_f": record.max_temp_f,
                    "procedure_ref": record.procedure_ref,
                },
            )
        return record

    def get_equipment(self, equipment_id: str) -> EquipmentRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
        if not row:
            return None
        return EquipmentRecord(
            id=row["id"],
            name=row["name"],
            equipment_type=EquipmentType(row["equipment_type"]),
            location=row["location"],
            min_temp_f=row["min_temp_f"],
            max_temp_f=row["max_temp_f"],
            inspection_interval_hours=row["inspection_interval_hours"],
            procedure_ref=row["procedure_ref"],
            status=EquipmentStatus(row["status"]),
            created_by=row["created_by"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    def list_equipment(self, equipment_type: EquipmentType | None = None) -> list[EquipmentRecord]:
        query = "SELECT * FROM equipment"
        params: tuple[Any, ...] = ()
        if equipment_type is not None:
            query += " WHERE equipment_type = ?"
            params = (equipment_type.value,)
        query += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            EquipmentRecord(
                id=r["id"],
                name=r["name"],
                equipment_type=EquipmentType(r["equipment_type"]),
                location=r["location"],
                min_temp_f=r["min_temp_f"],
                max_temp_f=r["max_temp_f"],
                inspection_interval_hours=r["inspection_interval_hours"],
                procedure_ref=r["procedure_ref"],
                status=EquipmentStatus(r["status"]),
                created_by=r["created_by"],
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    # --- Temperature Readings ---

    def record_temperature(self, payload: TemperatureReadingCreate) -> TemperatureReadingRecord:
        equipment = self.get_equipment(payload.equipment_id)
        if equipment is None:
            raise KeyError(f"Equipment not found: {payload.equipment_id}")

        out_of_range = (
            payload.temperature_f < equipment.min_temp_f
            or payload.temperature_f > equipment.max_temp_f
        )
        recorded_at = payload.recorded_at or _now()
        reading_id = _new_id("tmp")
        alert_id: str | None = None

        with self._connect() as conn:
            if out_of_range:
                alert_id = self._create_alert(
                    conn,
                    alert_type="temperature_out_of_range",
                    severity=AlertSeverity.CRITICAL,
                    message=(
                        f"{equipment.name} ({equipment.equipment_type.value}) recorded "
                        f"{payload.temperature_f:.1f}F outside configured range "
                        f"[{equipment.min_temp_f:.1f}F, {equipment.max_temp_f:.1f}F]"
                    ),
                    entity_type="temperature_reading",
                    entity_id=reading_id,
                )

            conn.execute(
                """
                INSERT INTO temperature_readings (
                    id, equipment_id, temperature_f, min_temp_f, max_temp_f,
                    out_of_range, recorded_by, recorded_at, notes, alert_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    reading_id,
                    equipment.id,
                    payload.temperature_f,
                    equipment.min_temp_f,
                    equipment.max_temp_f,
                    1 if out_of_range else 0,
                    payload.recorded_by,
                    recorded_at.isoformat(),
                    payload.notes,
                    alert_id,
                ),
            )
            self._record_audit(
                conn,
                actor=payload.recorded_by,
                action="temperature.recorded",
                entity_type="temperature_reading",
                entity_id=reading_id,
                details={
                    "equipment_id": equipment.id,
                    "temperature_f": payload.temperature_f,
                    "out_of_range": out_of_range,
                    "alert_id": alert_id,
                },
            )

        return TemperatureReadingRecord(
            id=reading_id,
            equipment_id=equipment.id,
            temperature_f=payload.temperature_f,
            min_temp_f=equipment.min_temp_f,
            max_temp_f=equipment.max_temp_f,
            out_of_range=out_of_range,
            recorded_by=payload.recorded_by,
            recorded_at=recorded_at,
            notes=payload.notes,
            alert_id=alert_id,
        )

    def list_temperature_readings(
        self, equipment_id: str | None = None, out_of_range_only: bool = False
    ) -> list[TemperatureReadingRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if equipment_id:
            clauses.append("equipment_id = ?")
            params.append(equipment_id)
        if out_of_range_only:
            clauses.append("out_of_range = 1")
        query = "SELECT * FROM temperature_readings"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY recorded_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [
            TemperatureReadingRecord(
                id=r["id"],
                equipment_id=r["equipment_id"],
                temperature_f=r["temperature_f"],
                min_temp_f=r["min_temp_f"],
                max_temp_f=r["max_temp_f"],
                out_of_range=bool(r["out_of_range"]),
                recorded_by=r["recorded_by"],
                recorded_at=datetime.fromisoformat(r["recorded_at"]),
                notes=r["notes"],
                alert_id=r["alert_id"],
            )
            for r in rows
        ]

    # --- Corrective Actions ---

    def record_corrective_action(self, payload: CorrectiveActionCreate) -> CorrectiveActionRecord:
        record = CorrectiveActionRecord(
            id=_new_id("ca"),
            reference_type=payload.reference_type,
            reference_id=payload.reference_id,
            action_taken=payload.action_taken,
            performed_by=payload.performed_by,
            resolved=payload.resolved,
            created_at=_now(),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO corrective_actions (
                    id, reference_type, reference_id, action_taken, performed_by, resolved, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.reference_type,
                    record.reference_id,
                    record.action_taken,
                    record.performed_by,
                    1 if record.resolved else 0,
                    record.created_at.isoformat(),
                ),
            )
            self._record_audit(
                conn,
                actor=payload.performed_by,
                action="corrective_action.recorded",
                entity_type="corrective_action",
                entity_id=record.id,
                details={
                    "reference_type": record.reference_type,
                    "reference_id": record.reference_id,
                    "resolved": record.resolved,
                },
            )
        return record

    def list_corrective_actions(self, reference_id: str | None = None) -> list[CorrectiveActionRecord]:
        query = "SELECT * FROM corrective_actions"
        params: tuple[Any, ...] = ()
        if reference_id:
            query += " WHERE reference_id = ?"
            params = (reference_id,)
        query += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            CorrectiveActionRecord(
                id=r["id"],
                reference_type=r["reference_type"],
                reference_id=r["reference_id"],
                action_taken=r["action_taken"],
                performed_by=r["performed_by"],
                resolved=bool(r["resolved"]),
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    # --- Inspections (Receiving & Storage) ---

    def record_inspection(self, payload: InspectionCreate) -> InspectionRecord:
        insp_id = _new_id("insp")
        created_at = _now()
        alert_id: str | None = None
        with self._connect() as conn:
            if payload.outcome == InspectionOutcome.FAIL:
                alert_id = self._create_alert(
                    conn,
                    alert_type="inspection_failed",
                    severity=AlertSeverity.WARNING,
                    message=(
                        f"{payload.inspection_type.value.title()} inspection failed at "
                        f"{payload.location} (lot={payload.lot_id or 'N/A'})"
                    ),
                    entity_type="inspection",
                    entity_id=insp_id,
                )
            conn.execute(
                """
                INSERT INTO inspections (
                    id, inspection_type, inspector, outcome, lot_id, location,
                    temperature_f, schedule_ref, notes, created_at, alert_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    insp_id,
                    payload.inspection_type.value,
                    payload.inspector,
                    payload.outcome.value,
                    payload.lot_id,
                    payload.location,
                    payload.temperature_f,
                    payload.schedule_ref,
                    payload.notes,
                    created_at.isoformat(),
                    alert_id,
                ),
            )
            self._record_audit(
                conn,
                actor=payload.inspector,
                action="inspection.recorded",
                entity_type="inspection",
                entity_id=insp_id,
                details={
                    "inspection_type": payload.inspection_type.value,
                    "outcome": payload.outcome.value,
                    "lot_id": payload.lot_id,
                },
            )
        return InspectionRecord(
            id=insp_id,
            inspection_type=payload.inspection_type,
            inspector=payload.inspector,
            outcome=payload.outcome,
            lot_id=payload.lot_id,
            location=payload.location,
            temperature_f=payload.temperature_f,
            schedule_ref=payload.schedule_ref,
            notes=payload.notes,
            created_at=created_at,
            alert_id=alert_id,
        )

    def list_inspections(self, inspection_type: InspectionType | None = None) -> list[InspectionRecord]:
        query = "SELECT * FROM inspections"
        params: tuple[Any, ...] = ()
        if inspection_type:
            query += " WHERE inspection_type = ?"
            params = (inspection_type.value,)
        query += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            InspectionRecord(
                id=r["id"],
                inspection_type=InspectionType(r["inspection_type"]),
                inspector=r["inspector"],
                outcome=InspectionOutcome(r["outcome"]),
                lot_id=r["lot_id"],
                location=r["location"],
                temperature_f=r["temperature_f"],
                schedule_ref=r["schedule_ref"],
                notes=r["notes"],
                created_at=datetime.fromisoformat(r["created_at"]),
                alert_id=r["alert_id"],
            )
            for r in rows
        ]

    # --- Cleaning Checklists ---

    def record_cleaning_checklist(self, payload: CleaningChecklistCreate) -> CleaningChecklistRecord:
        all_passed = all(payload.checklist_items.values())
        record = CleaningChecklistRecord(
            id=_new_id("cln"),
            area=payload.area,
            completed_by=payload.completed_by,
            checklist_items=payload.checklist_items,
            all_passed=all_passed,
            schedule_ref=payload.schedule_ref,
            notes=payload.notes,
            created_at=_now(),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO cleaning_checklists (
                    id, area, completed_by, checklist_items, all_passed, schedule_ref, notes, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.area,
                    record.completed_by,
                    json.dumps(record.checklist_items),
                    1 if record.all_passed else 0,
                    record.schedule_ref,
                    record.notes,
                    record.created_at.isoformat(),
                ),
            )
            self._record_audit(
                conn,
                actor=payload.completed_by,
                action="cleaning_checklist.recorded",
                entity_type="cleaning_checklist",
                entity_id=record.id,
                details={"area": record.area, "all_passed": record.all_passed},
            )
        return record

    def list_cleaning_checklists(self) -> list[CleaningChecklistRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM cleaning_checklists ORDER BY created_at DESC").fetchall()
        return [
            CleaningChecklistRecord(
                id=r["id"],
                area=r["area"],
                completed_by=r["completed_by"],
                checklist_items=json.loads(r["checklist_items"]),
                all_passed=bool(r["all_passed"]),
                schedule_ref=r["schedule_ref"],
                notes=r["notes"],
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    # --- Food Safety Incidents ---

    def record_incident(self, payload: FoodSafetyIncidentCreate) -> FoodSafetyIncidentRecord:
        inc_id = _new_id("inc")
        created_at = _now()
        alert_severity = (
            AlertSeverity.CRITICAL
            if payload.severity in (IncidentSeverity.HIGH, IncidentSeverity.CRITICAL)
            else AlertSeverity.WARNING
        )
        with self._connect() as conn:
            alert_id = self._create_alert(
                conn,
                alert_type="food_safety_incident",
                severity=alert_severity,
                message=f"Food safety incident ({payload.severity.value}): {payload.title}",
                entity_type="incident",
                entity_id=inc_id,
            )
            conn.execute(
                """
                INSERT INTO incidents (
                    id, title, severity, description, reported_by, affected_lot_ids, status, created_at, alert_id
                ) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)
                """,
                (
                    inc_id,
                    payload.title,
                    payload.severity.value,
                    payload.description,
                    payload.reported_by,
                    json.dumps(payload.affected_lot_ids),
                    created_at.isoformat(),
                    alert_id,
                ),
            )
            self._record_audit(
                conn,
                actor=payload.reported_by,
                action="incident.recorded",
                entity_type="incident",
                entity_id=inc_id,
                details={
                    "title": payload.title,
                    "severity": payload.severity.value,
                    "affected_lot_ids": payload.affected_lot_ids,
                },
            )
        return FoodSafetyIncidentRecord(
            id=inc_id,
            title=payload.title,
            severity=payload.severity,
            description=payload.description,
            reported_by=payload.reported_by,
            affected_lot_ids=payload.affected_lot_ids,
            status="open",
            created_at=created_at,
            alert_id=alert_id,
        )

    def list_incidents(self) -> list[FoodSafetyIncidentRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM incidents ORDER BY created_at DESC").fetchall()
        return [
            FoodSafetyIncidentRecord(
                id=r["id"],
                title=r["title"],
                severity=IncidentSeverity(r["severity"]),
                description=r["description"],
                reported_by=r["reported_by"],
                affected_lot_ids=json.loads(r["affected_lot_ids"]),
                status=r["status"],
                created_at=datetime.fromisoformat(r["created_at"]),
                alert_id=r["alert_id"],
            )
            for r in rows
        ]

    # --- Quarantine & Recall ---

    def create_quarantine(self, payload: QuarantineCreate) -> QuarantineRecord:
        record = QuarantineRecord(
            id=_new_id("qar"),
            lot_id=payload.lot_id,
            reason=payload.reason,
            initiated_by=payload.initiated_by,
            active=True,
            created_at=_now(),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO quarantines (
                    id, lot_id, reason, initiated_by, active, created_at,
                    released_by, released_at, resolution_notes
                ) VALUES (?, ?, ?, ?, 1, ?, NULL, NULL, NULL)
                """,
                (
                    record.id,
                    record.lot_id,
                    record.reason,
                    record.initiated_by,
                    record.created_at.isoformat(),
                ),
            )
            self._create_alert(
                conn,
                alert_type="lot_quarantined",
                severity=AlertSeverity.WARNING,
                message=f"Lot {record.lot_id} quarantined: {record.reason}",
                entity_type="quarantine",
                entity_id=record.id,
            )
            self._record_audit(
                conn,
                actor=payload.initiated_by,
                action="quarantine.created",
                entity_type="quarantine",
                entity_id=record.id,
                details={"lot_id": record.lot_id, "reason": record.reason},
            )
        return record

    def release_quarantine(self, quarantine_id: str, payload: QuarantineRelease) -> QuarantineRecord:
        released_at = _now()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM quarantines WHERE id = ?", (quarantine_id,)).fetchone()
            if not row:
                raise KeyError(f"Quarantine record not found: {quarantine_id}")
            conn.execute(
                """
                UPDATE quarantines
                SET active = 0, released_by = ?, released_at = ?, resolution_notes = ?
                WHERE id = ?
                """,
                (payload.released_by, released_at.isoformat(), payload.resolution_notes, quarantine_id),
            )
            self._record_audit(
                conn,
                actor=payload.released_by,
                action="quarantine.released",
                entity_type="quarantine",
                entity_id=quarantine_id,
                details={"lot_id": row["lot_id"], "resolution_notes": payload.resolution_notes},
            )
            updated = conn.execute("SELECT * FROM quarantines WHERE id = ?", (quarantine_id,)).fetchone()
        return QuarantineRecord(
            id=updated["id"],
            lot_id=updated["lot_id"],
            reason=updated["reason"],
            initiated_by=updated["initiated_by"],
            active=bool(updated["active"]),
            created_at=datetime.fromisoformat(updated["created_at"]),
            released_by=updated["released_by"],
            released_at=datetime.fromisoformat(updated["released_at"]) if updated["released_at"] else None,
            resolution_notes=updated["resolution_notes"],
        )

    def list_quarantines(self, active_only: bool = False) -> list[QuarantineRecord]:
        query = "SELECT * FROM quarantines"
        if active_only:
            query += " WHERE active = 1"
        query += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [
            QuarantineRecord(
                id=r["id"],
                lot_id=r["lot_id"],
                reason=r["reason"],
                initiated_by=r["initiated_by"],
                active=bool(r["active"]),
                created_at=datetime.fromisoformat(r["created_at"]),
                released_by=r["released_by"],
                released_at=datetime.fromisoformat(r["released_at"]) if r["released_at"] else None,
                resolution_notes=r["resolution_notes"],
            )
            for r in rows
        ]

    def create_recall(self, payload: RecallCreate) -> RecallRecord:
        record = RecallRecord(
            id=_new_id("rcl"),
            lot_id=payload.lot_id,
            recall_notice_ref=payload.recall_notice_ref,
            reason=payload.reason,
            initiated_by=payload.initiated_by,
            active=True,
            created_at=_now(),
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO recalls (id, lot_id, recall_notice_ref, reason, initiated_by, active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    record.id,
                    record.lot_id,
                    record.recall_notice_ref,
                    record.reason,
                    record.initiated_by,
                    record.created_at.isoformat(),
                ),
            )
            self._create_alert(
                conn,
                alert_type="lot_recalled",
                severity=AlertSeverity.CRITICAL,
                message=f"RECALL {record.recall_notice_ref} on lot {record.lot_id}: {record.reason}",
                entity_type="recall",
                entity_id=record.id,
            )
            self._record_audit(
                conn,
                actor=payload.initiated_by,
                action="recall.created",
                entity_type="recall",
                entity_id=record.id,
                details={
                    "lot_id": record.lot_id,
                    "recall_notice_ref": record.recall_notice_ref,
                    "reason": record.reason,
                },
            )
        return record

    def list_recalls(self, active_only: bool = False) -> list[RecallRecord]:
        query = "SELECT * FROM recalls"
        if active_only:
            query += " WHERE active = 1"
        query += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [
            RecallRecord(
                id=r["id"],
                lot_id=r["lot_id"],
                recall_notice_ref=r["recall_notice_ref"],
                reason=r["reason"],
                initiated_by=r["initiated_by"],
                active=bool(r["active"]),
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    # --- Distribution Eligibility Guard ---

    def check_distribution_eligibility(self, lot_id: str) -> DistributionEligibilityResult:
        reasons: list[str] = []
        with self._connect() as conn:
            q_rows = conn.execute(
                "SELECT id, reason FROM quarantines WHERE lot_id = ? AND active = 1",
                (lot_id,),
            ).fetchall()
            for r in q_rows:
                reasons.append(f"Active quarantine ({r['id']}): {r['reason']}")

            rc_rows = conn.execute(
                "SELECT id, recall_notice_ref, reason FROM recalls WHERE lot_id = ? AND active = 1",
                (lot_id,),
            ).fetchall()
            for r in rc_rows:
                reasons.append(f"Active recall ({r['recall_notice_ref']}): {r['reason']}")

            failed_insp = conn.execute(
                "SELECT id, inspection_type FROM inspections WHERE lot_id = ? AND outcome = 'fail'",
                (lot_id,),
            ).fetchall()
            for r in failed_insp:
                reasons.append(f"Failed {r['inspection_type']} inspection ({r['id']})")

        return DistributionEligibilityResult(
            lot_id=lot_id,
            eligible=len(reasons) == 0,
            reasons=reasons,
        )

    # --- Alerts & Audit History ---

    def list_alerts(self, unacknowledged_only: bool = False) -> list[FoodSafetyAlert]:
        query = "SELECT * FROM alerts"
        if unacknowledged_only:
            query += " WHERE acknowledged = 0"
        query += " ORDER BY created_at DESC"
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        return [
            FoodSafetyAlert(
                id=r["id"],
                alert_type=r["alert_type"],
                severity=AlertSeverity(r["severity"]),
                message=r["message"],
                entity_type=r["entity_type"],
                entity_id=r["entity_id"],
                acknowledged=bool(r["acknowledged"]),
                acknowledged_by=r["acknowledged_by"],
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]

    def acknowledge_alert(self, alert_id: str, acknowledged_by: str) -> FoodSafetyAlert:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
            if not row:
                raise KeyError(f"Alert not found: {alert_id}")
            conn.execute(
                "UPDATE alerts SET acknowledged = 1, acknowledged_by = ? WHERE id = ?",
                (acknowledged_by, alert_id),
            )
            self._record_audit(
                conn,
                actor=acknowledged_by,
                action="alert.acknowledged",
                entity_type="alert",
                entity_id=alert_id,
                details={"alert_type": row["alert_type"]},
            )
            updated = conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        return FoodSafetyAlert(
            id=updated["id"],
            alert_type=updated["alert_type"],
            severity=AlertSeverity(updated["severity"]),
            message=updated["message"],
            entity_type=updated["entity_type"],
            entity_id=updated["entity_id"],
            acknowledged=bool(updated["acknowledged"]),
            acknowledged_by=updated["acknowledged_by"],
            created_at=datetime.fromisoformat(updated["created_at"]),
        )

    def list_audit_history(self, entity_type: str | None = None, limit: int = 100) -> list[AuditEntry]:
        query = "SELECT * FROM audit_log"
        params: list[Any] = []
        if entity_type:
            query += " WHERE entity_type = ?"
            params.append(entity_type)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [
            AuditEntry(
                id=r["id"],
                actor=r["actor"],
                action=r["action"],
                entity_type=r["entity_type"],
                entity_id=r["entity_id"],
                details=json.loads(r["details"]),
                created_at=datetime.fromisoformat(r["created_at"]),
            )
            for r in rows
        ]
