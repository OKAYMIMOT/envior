"""Unit tests for PR 0.5 — Durable job-runtime assessment."""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))

from app.db import Base  # noqa: E402
from app.jobs_routes import (  # noqa: E402
    JobCreate,
    JobRecord,
    cancel_job,
    create_job,
    resume_job,
)
from app.jobs_routes import router as jobs_router  # noqa: E402

from packages.common_models.rbac import Role  # noqa: E402
from workers.jobs.sqs_worker import (  # noqa: E402
    poll_once,
    process_durable_job,
    recover_interrupted_jobs,
)


def _setup_db(tmp_path: Path) -> str:
    db_url = f"sqlite:///{tmp_path / 'jobs.db'}"
    eng = create_engine(db_url)
    Base.metadata.create_all(eng)
    eng.dispose()
    return db_url


def test_create_job_idempotency(tmp_path: Path) -> None:
    db_url = _setup_db(tmp_path)
    eng = create_engine(db_url)
    with Session(eng) as db:
        payload = JobCreate(
            job_type="repo_analyze",
            target="/tmp/repo",
            idempotency_key="idem-key-1",
            max_attempts=3,
        )
        first = create_job(payload, db, list(Role)[0])
        second = create_job(payload, db, list(Role)[0])
        assert first["id"] == second["id"]
        assert db.query(JobRecord).count() == 1
    eng.dispose()


def test_duplicate_delivery_skips_terminal_job(tmp_path: Path) -> None:
    db_url = _setup_db(tmp_path)
    eng = create_engine(db_url)
    with Session(eng) as db:
        job = create_job(
            JobCreate(job_type="repo_analyze", target="/tmp/repo", idempotency_key="idem-2"),
            db,
            list(Role)[0],
        )
        job_id = job["id"]
    eng.dispose()

    calls = 0

    def _handler(_msg: dict) -> dict:
        nonlocal calls
        calls += 1
        return {"status": "SUCCEEDED", "checkpoint": {"step": 2}}

    first = process_durable_job(db_url, {"job_id": job_id}, handler=_handler)
    second = process_durable_job(db_url, {"job_id": job_id}, handler=_handler)

    assert first["status"] == "SUCCEEDED"
    assert second["skipped"] is True
    assert second["status"] == "SUCCEEDED"
    assert calls == 1


def test_retries_and_checkpoint_resumability(tmp_path: Path) -> None:
    db_url = _setup_db(tmp_path)
    eng = create_engine(db_url)
    with Session(eng) as db:
        job = create_job(
            JobCreate(job_type="repo_analyze", target="/tmp/repo", max_attempts=2),
            db,
            list(Role)[0],
        )
        job_id = job["id"]
    eng.dispose()

    def _flaky_handler(msg: dict) -> dict:
        if msg["attempt"] == 1:
            return {"status": "FAILED", "error": "transient", "checkpoint": {"step": 1}}
        assert msg["checkpoint"] == {"step": 1}
        return {"status": "SUCCEEDED", "checkpoint": {"step": 2}}

    r1 = process_durable_job(db_url, {"job_id": job_id}, handler=_flaky_handler)
    assert r1["status"] == "QUEUED"
    assert r1["attempt"] == 1

    r2 = process_durable_job(db_url, {"job_id": job_id}, handler=_flaky_handler)
    assert r2["status"] == "SUCCEEDED"
    assert r2["attempt"] == 2


def test_recover_interrupted_jobs_and_resume_endpoint(tmp_path: Path) -> None:
    db_url = _setup_db(tmp_path)
    eng = create_engine(db_url)
    with Session(eng) as db:
        job = create_job(
            JobCreate(job_type="repo_analyze", target="/tmp/repo", max_attempts=3),
            db,
            list(Role)[0],
        )
        record = db.get(JobRecord, job["id"])
        assert record is not None
        record.status = "RUNNING"
        record.attempt_count = 1
        db.commit()
        job_id = job["id"]
    eng.dispose()

    recovered = recover_interrupted_jobs(db_url)
    assert recovered == [job_id]

    eng = create_engine(db_url)
    with Session(eng) as db:
        record = db.get(JobRecord, job_id)
        assert record is not None
        assert record.status == "QUEUED"
        resumed = resume_job(job_id, db, list(Role)[0])
        assert resumed["status"] == "QUEUED"
    eng.dispose()


def test_duplicate_delivery_skips_in_flight_and_failed_jobs(tmp_path: Path) -> None:
    db_url = _setup_db(tmp_path)
    eng = create_engine(db_url)
    with Session(eng) as db:
        running_job = create_job(
            JobCreate(job_type="repo_analyze", target="/tmp/repo", max_attempts=3),
            db,
            list(Role)[0],
        )
        failed_job = create_job(
            JobCreate(job_type="repo_analyze", target="/tmp/repo", max_attempts=1),
            db,
            list(Role)[0],
        )
        rec_run = db.get(JobRecord, running_job["id"])
        rec_fail = db.get(JobRecord, failed_job["id"])
        assert rec_run is not None and rec_fail is not None
        rec_run.status = "RUNNING"
        rec_run.attempt_count = 1
        rec_fail.status = "FAILED"
        rec_fail.attempt_count = 1
        db.commit()
        running_id = running_job["id"]
        failed_id = failed_job["id"]
    eng.dispose()

    calls = 0

    def _handler(_msg: dict) -> dict:
        nonlocal calls
        calls += 1
        return {"status": "SUCCEEDED"}

    res_running = process_durable_job(db_url, {"job_id": running_id}, handler=_handler)
    res_failed = process_durable_job(db_url, {"job_id": failed_id}, handler=_handler)

    assert res_running["skipped"] is True
    assert res_running["status"] == "RUNNING"
    assert res_failed["skipped"] is True
    assert res_failed["status"] == "FAILED"
    assert calls == 0


def test_cancellation_during_execution_is_preserved(tmp_path: Path) -> None:
    db_url = _setup_db(tmp_path)
    eng = create_engine(db_url)
    with Session(eng) as db:
        job = create_job(
            JobCreate(job_type="repo_analyze", target="/tmp/repo", max_attempts=2),
            db,
            list(Role)[0],
        )
        job_id = job["id"]
    eng.dispose()

    def _handler_with_cancel(_msg: dict) -> dict:
        e = create_engine(db_url)
        with Session(e) as s:
            cancel_job(job_id, s, list(Role)[0])
        e.dispose()
        return {"status": "SUCCEEDED"}

    res = process_durable_job(db_url, {"job_id": job_id}, handler=_handler_with_cancel)
    assert res["status"] == "CANCELLED"

    eng = create_engine(db_url)
    with Session(eng) as db:
        rec = db.get(JobRecord, job_id)
        assert rec is not None
        assert rec.status == "CANCELLED"
    eng.dispose()


def test_poll_once_retains_message_on_retryable_queued_status() -> None:
    import json

    class _FakeSqs:
        def __init__(self) -> None:
            self.deleted: list[str] = []

        def receive_message(self, **_kw: object) -> dict:
            return {
                "Messages": [
                    {"ReceiptHandle": "rh-retry", "Body": json.dumps({"job_id": "j-retry"})},
                    {"ReceiptHandle": "rh-done", "Body": json.dumps({"job_id": "j-done"})},
                ]
            }

        def delete_message(self, *, ReceiptHandle: str, **_kw: object) -> None:
            self.deleted.append(ReceiptHandle)

    sqs = _FakeSqs()

    def _handler(msg: dict) -> dict:
        return {"status": "QUEUED" if msg["job_id"] == "j-retry" else "SUCCEEDED"}

    outcomes = poll_once(sqs, "https://sqs.example/jobs", handler=_handler)
    assert [o["status"] for o in outcomes] == ["QUEUED", "SUCCEEDED"]
    assert sqs.deleted == ["rh-done"]


def test_jobs_router_has_single_resume_route_and_assessment_doc_exists() -> None:
    resume_routes = [r for r in jobs_router.routes if getattr(r, "path", "").endswith("/resume")]
    assert len(resume_routes) == 1

    doc = (
        Path(__file__).resolve().parents[2]
        / "docs"
        / "discovery-network"
        / "PR-0.5-DURABLE-JOB-RUNTIME-ASSESSMENT.md"
    )
    assert doc.exists()
    content = doc.read_text(encoding="utf-8")
    assert "PR 0.5" in content
    assert "idempotency" in content.lower()
    assert "recover_interrupted_jobs" in content
