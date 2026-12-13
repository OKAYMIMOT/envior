"""Unit tests for PR 0.5 — Durable job-runtime assessment."""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps" / "control-plane"))

from app.db import Base  # noqa: E402
from app.jobs_routes import JobCreate, JobRecord, create_job, resume_job  # noqa: E402
from packages.common_models.rbac import Role  # noqa: E402
from workers.jobs.sqs_worker import process_durable_job, recover_interrupted_jobs  # noqa: E402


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
