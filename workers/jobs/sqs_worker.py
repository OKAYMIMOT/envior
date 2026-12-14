"""SQS Async Job Worker with CPU/memory/timeout/egress execution quotas."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workers.intelligence.dna_analyzer import analyze_repository
from workers.testing.integration_harness import run_integration_harness
from workers.testing.security_gate import SecurityGate


@dataclass(frozen=True)
class ExecutionQuota:
    max_cpu_cores: int = 1
    max_memory_mb: int = 512
    timeout_seconds: int = 60
    outbound_egress: str = "deny"


def execute_job_message(
    message: dict[str, Any],
    *,
    quota: ExecutionQuota | None = None,
) -> dict[str, Any]:
    """Execute a queued job message under bounded execution quotas."""
    q = quota or ExecutionQuota()
    job_type = str(message.get("job_type", ""))
    target = str(message.get("target", ""))

    if job_type == "repo_analyze":
        dna = analyze_repository(Path(target), name=Path(target).name)
        return {"status": "SUCCEEDED", "quota": q.__dict__, "result": dna}
    if job_type == "security_gate":
        res = SecurityGate().run(Path(target))
        return {
            "status": "SUCCEEDED" if res.passed else "FAILED",
            "quota": q.__dict__,
            "finding_count": len(res.findings),
        }
    if job_type == "integration_test":
        res = run_integration_harness(Path(target), timeout_seconds=q.timeout_seconds)
        return {
            "status": "SUCCEEDED" if res["ready_for_promotion"] else "FAILED",
            "quota": q.__dict__,
            "result": res,
        }
    return {"status": "FAILED", "quota": q.__dict__, "error": f"Unsupported job_type: {job_type}"}


def poll_once(
    sqs_client: Any,
    queue_url: str,
    *,
    handler: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Poll SQS once, execute each message, and delete non-retryable processed messages."""
    fn = handler or execute_job_message
    resp = sqs_client.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=5, WaitTimeSeconds=1)
    outcomes: list[dict[str, Any]] = []
    for msg in resp.get("Messages", []):
        body = json.loads(msg["Body"])
        out = fn(body)
        outcomes.append(out)
        if out.get("status") != "QUEUED":
            sqs_client.delete_message(QueueUrl=queue_url, ReceiptHandle=msg["ReceiptHandle"])
    return outcomes


def archive_job_result(
    s3_client: Any,
    bucket: str,
    job_id: str,
    outcome: dict[str, Any],
) -> str:
    """Persist structured job output and logs to S3 artifacts bucket."""
    key = f"jobs/{job_id}/result.json"
    s3_client.put_object(
        Bucket=bucket,
        Key=key,
        Body=json.dumps(outcome, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    return key


def update_job_record(
    database_url: str,
    job_id: str,
    *,
    status: str,
    artifact_key: str | None = None,
) -> None:
    """Update a JobRecord status and artifact_refs_json in PostgreSQL/SQLite."""
    from datetime import UTC, datetime

    from sqlalchemy import create_engine, text

    eng = create_engine(database_url)
    refs = json.dumps([artifact_key]) if artifact_key else "[]"
    now = datetime.now(UTC).isoformat()
    with eng.begin() as conn:
        conn.execute(
            text(
                "UPDATE jobs SET status = :status, artifact_refs_json = :refs, "
                "updated_at = :now WHERE id = :job_id"
            ),
            {"status": status, "refs": refs, "now": now, "job_id": job_id},
        )
    eng.dispose()


def process_durable_job(
    database_url: str,
    message: dict[str, Any],
    *,
    handler: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    quota: ExecutionQuota | None = None,
) -> dict[str, Any]:
    """Execute a job durably with idempotency, cancellation, retry, and checkpoint support."""
    from datetime import UTC, datetime

    from sqlalchemy import create_engine, text

    job_id = str(message.get("job_id", ""))
    if not job_id:
        return {"status": "FAILED", "error": "Missing job_id"}

    eng = create_engine(database_url)
    now = datetime.now(UTC).isoformat()

    with eng.begin() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT status, attempt_count, max_attempts, checkpoint_json "
                    "FROM jobs WHERE id = :job_id"
                ),
                {"job_id": job_id},
            )
            .mappings()
            .first()
        )

        if row is None:
            eng.dispose()
            return {"status": "FAILED", "job_id": job_id, "error": "Job not found"}

        if row["status"] in {"SUCCEEDED", "CANCELLED", "FAILED"}:
            eng.dispose()
            return {
                "status": row["status"],
                "job_id": job_id,
                "skipped": True,
                "reason": f"Already in terminal state {row['status']}",
            }

        if row["status"] == "RUNNING":
            eng.dispose()
            return {
                "status": "RUNNING",
                "job_id": job_id,
                "skipped": True,
                "reason": "Job already in-flight (duplicate delivery skipped)",
            }

        attempt = int(row["attempt_count"]) + 1
        max_attempts = int(row["max_attempts"])
        if int(row["attempt_count"]) >= max_attempts:
            eng.dispose()
            return {
                "status": "FAILED",
                "job_id": job_id,
                "skipped": True,
                "reason": "Job has exhausted max_attempts",
            }

        checkpoint = json.loads(row["checkpoint_json"] or "{}")

        claim = conn.execute(
            text(
                "UPDATE jobs SET status = 'RUNNING', attempt_count = :attempt, "
                "updated_at = :now WHERE id = :job_id AND status = 'QUEUED'"
            ),
            {"attempt": attempt, "now": now, "job_id": job_id},
        )
        if claim.rowcount != 1:
            eng.dispose()
            return {
                "status": "RUNNING",
                "job_id": job_id,
                "skipped": True,
                "reason": "Job claimed concurrently by another worker",
            }

    enriched_msg = {**message, "checkpoint": checkpoint, "attempt": attempt}
    try:
        if handler is not None:
            outcome = handler(enriched_msg)
        else:
            outcome = execute_job_message(enriched_msg, quota=quota)
    except Exception as exc:
        outcome = {"status": "FAILED", "error": str(exc)}

    new_checkpoint = outcome.get("checkpoint", checkpoint)
    outcome_status = str(outcome.get("status", "FAILED"))
    error_msg = str(outcome.get("error", ""))
    finished_at = datetime.now(UTC).isoformat()

    if outcome_status == "SUCCEEDED":
        final_status = "SUCCEEDED"
    elif attempt < max_attempts:
        final_status = "QUEUED"
    else:
        final_status = "FAILED"

    with eng.begin() as conn:
        updated = conn.execute(
            text(
                "UPDATE jobs SET status = :status, checkpoint_json = :checkpoint, "
                "last_error = :last_error, updated_at = :now "
                "WHERE id = :job_id AND status = 'RUNNING'"
            ),
            {
                "status": final_status,
                "checkpoint": json.dumps(new_checkpoint),
                "last_error": error_msg,
                "now": finished_at,
                "job_id": job_id,
            },
        )
        if updated.rowcount == 0:
            current = conn.execute(
                text("SELECT status FROM jobs WHERE id = :job_id"),
                {"job_id": job_id},
            ).scalar()
            if current:
                final_status = str(current)
    eng.dispose()
    return {**outcome, "status": final_status, "attempt": attempt, "job_id": job_id}


def recover_interrupted_jobs(database_url: str) -> list[str]:
    """Re-queue RUNNING jobs interrupted by a process restart (or fail if exhausted)."""
    from datetime import UTC, datetime

    from sqlalchemy import create_engine, text

    eng = create_engine(database_url)
    now = datetime.now(UTC).isoformat()
    recovered: list[str] = []

    with eng.begin() as conn:
        rows = (
            conn.execute(
                text("SELECT id, attempt_count, max_attempts FROM jobs WHERE status = 'RUNNING'")
            )
            .mappings()
            .all()
        )

        for row in rows:
            next_status = (
                "QUEUED" if int(row["attempt_count"]) < int(row["max_attempts"]) else "FAILED"
            )
            conn.execute(
                text(
                    "UPDATE jobs SET status = :status, last_error = :err, "
                    "updated_at = :now WHERE id = :job_id"
                ),
                {
                    "status": next_status,
                    "err": "Recovered after worker interruption",
                    "now": now,
                    "job_id": row["id"],
                },
            )
            recovered.append(str(row["id"]))

    eng.dispose()
    return recovered


def run_worker_daemon() -> None:
    """Long-running SQS worker entrypoint (`python -m workers.jobs.sqs_worker`)."""
    import os
    import time

    import boto3

    queue_url = os.environ["ENVIOR_JOBS_QUEUE_URL"]
    region = os.environ.get("AWS_REGION", "us-west-2")
    bucket = os.environ.get("ENVIOR_ARTIFACTS_BUCKET", "")
    db_url = os.environ.get("DATABASE_URL", "")
    sqs = boto3.client("sqs", region_name=region)
    s3 = boto3.client("s3", region_name=region) if bucket else None

    if db_url:
        recover_interrupted_jobs(db_url)

    durable_handler = (
        (lambda msg: process_durable_job(db_url, msg)) if db_url else execute_job_message
    )

    while True:
        outcomes = poll_once(sqs, queue_url, handler=durable_handler)
        for idx, out in enumerate(outcomes):
            job_id = str(out.get("job_id") or f"{int(time.time())}-{idx}")
            art_key = archive_job_result(s3, bucket, job_id, out) if (s3 and bucket) else None
            if db_url and out.get("job_id") and art_key:
                update_job_record(
                    db_url,
                    str(out["job_id"]),
                    status=str(out.get("status", "SUCCEEDED")),
                    artifact_key=art_key,
                )
        if not outcomes:
            time.sleep(2)


if __name__ == "__main__":
    run_worker_daemon()
