"""PR 1.8 — Repository Truth Over Assumptions Engine.

Provides authoritative, evidence-backed inspection of the current repository
(branch, commits, working tree, files, tests, migrations, workflows) and
verifies feature status and agent claims against actual repository truth
rather than stale plans or assumptions.
"""

from __future__ import annotations

import subprocess
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class FeatureVerificationStatus(StrEnum):
    IMPLEMENTED = "implemented"
    PARTIAL = "partial"
    SIMULATED = "simulated"
    BROKEN = "broken"
    PRODUCTION_VERIFIED = "production_verified"
    NOT_IMPLEMENTED = "not_implemented"
    BLOCKED = "blocked"


class ClaimActionType(StrEnum):
    INSPECTED = "inspected"
    EXECUTED = "executed"
    DEPLOYED = "deployed"
    MERGED = "merged"
    VERIFIED = "verified"


@dataclass
class CommitSummary:
    sha: str
    subject: str
    author: str = ""
    date: str = ""


@dataclass
class RepoSnapshot:
    repo_path: str
    captured_at: str
    branch: str
    head_sha: str
    is_dirty: bool
    modified_files: list[str] = field(default_factory=list)
    untracked_files: list[str] = field(default_factory=list)
    recent_commits: list[CommitSummary] = field(default_factory=list)
    python_file_count: int = 0
    test_file_count: int = 0
    migration_file_count: int = 0
    workflow_file_count: int = 0
    dashboard_component_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["recent_commits"] = [asdict(c) for c in self.recent_commits]
        return data


@dataclass
class EvidenceRecord:
    evidence_id: str
    kind: str  # inspected | executed | deployed | merged | verified
    target: str
    summary: str
    recorded_at: str
    exit_code: int | None = None
    commit_sha: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FeatureTruthAudit:
    feature_id: str
    name: str
    status: FeatureVerificationStatus
    existing_files: list[str] = field(default_factory=list)
    missing_files: list[str] = field(default_factory=list)
    existing_tests: list[str] = field(default_factory=list)
    missing_tests: list[str] = field(default_factory=list)
    simulated_hits: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    audited_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        return data


@dataclass
class ClaimVerificationResult:
    claim_type: str
    target: str
    allowed: bool
    reason: str
    matched_evidence_ids: list[str] = field(default_factory=list)
    checked_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _run_git(repo_path: Path, args: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.returncode, (proc.stdout or "").strip()
    except Exception:
        return 1, ""


class RepoTruthEngine:
    """Authoritative repository inspection and claim-verification engine."""

    def __init__(self, repo_path: str | Path | None = None) -> None:
        self.repo_path = (
            Path(repo_path).resolve() if repo_path else Path(__file__).resolve().parents[2]
        )
        self._evidence: dict[str, EvidenceRecord] = {}
        self._audits: dict[str, FeatureTruthAudit] = {}

    def inspect_repository(self, repo_path: str | Path | None = None) -> RepoSnapshot:
        target = Path(repo_path).resolve() if repo_path else self.repo_path

        rc_branch, branch = _run_git(target, ["rev-parse", "--abbrev-ref", "HEAD"])
        if rc_branch != 0 or not branch:
            branch = "unknown"

        rc_sha, head_sha = _run_git(target, ["rev-parse", "--short", "HEAD"])
        if rc_sha != 0 or not head_sha:
            head_sha = "unknown"

        rc_status, status_out = _run_git(target, ["status", "--porcelain"])
        modified: list[str] = []
        untracked: list[str] = []
        if rc_status == 0 and status_out:
            for line in status_out.splitlines():
                if not line:
                    continue
                code = line[:2]
                rel = line[3:].strip()
                if code == "??":
                    untracked.append(rel)
                else:
                    modified.append(rel)

        rc_log, log_out = _run_git(
            target,
            ["log", "-n", "8", "--pretty=format:%h|%s|%an|%ad", "--date=short"],
        )
        recent_commits: list[CommitSummary] = []
        if rc_log == 0 and log_out:
            for line in log_out.splitlines():
                parts = line.split("|", 3)
                if len(parts) >= 2:
                    recent_commits.append(
                        CommitSummary(
                            sha=parts[0],
                            subject=parts[1],
                            author=parts[2] if len(parts) > 2 else "",
                            date=parts[3] if len(parts) > 3 else "",
                        )
                    )

        py_count = 0
        test_count = 0
        migration_count = 0
        workflow_count = 0
        dashboard_component_count = 0

        ignore_dirs = {
            ".git",
            "node_modules",
            ".venv",
            "venv",
            "__pycache__",
            ".pytest_cache",
            "dist",
            "build",
        }
        if target.exists():
            for path in target.rglob("*"):
                if any(part in ignore_dirs for part in path.parts):
                    continue
                if not path.is_file():
                    continue
                rel_posix = path.relative_to(target).as_posix()
                if path.suffix == ".py":
                    py_count += 1
                    if path.name.startswith("test_") or "/tests/" in f"/{rel_posix}":
                        test_count += 1
                if (
                    "migrations/" in rel_posix or "alembic/versions/" in rel_posix
                ) and path.suffix in {".py", ".sql"}:
                    migration_count += 1
                if rel_posix.startswith(".github/workflows/") and path.suffix in {".yml", ".yaml"}:
                    workflow_count += 1
                if rel_posix.startswith("apps/dashboard/src/components/") and path.suffix in {
                    ".tsx",
                    ".ts",
                }:
                    dashboard_component_count += 1

        snapshot = RepoSnapshot(
            repo_path=str(target),
            captured_at=_utc_now(),
            branch=branch,
            head_sha=head_sha,
            is_dirty=bool(modified or untracked),
            modified_files=modified[:50],
            untracked_files=untracked[:50],
            recent_commits=recent_commits,
            python_file_count=py_count,
            test_file_count=test_count,
            migration_file_count=migration_count,
            workflow_file_count=workflow_count,
            dashboard_component_count=dashboard_component_count,
        )
        return snapshot

    def record_evidence(
        self,
        kind: str,
        target: str,
        summary: str,
        exit_code: int | None = None,
        commit_sha: str | None = None,
    ) -> EvidenceRecord:
        evidence_id = f"ev-{uuid.uuid4().hex[:10]}"
        record = EvidenceRecord(
            evidence_id=evidence_id,
            kind=kind.strip().lower(),
            target=target.strip(),
            summary=summary.strip(),
            recorded_at=_utc_now(),
            exit_code=exit_code,
            commit_sha=commit_sha,
        )
        self._evidence[evidence_id] = record
        return record

    def audit_feature(
        self,
        feature_id: str,
        name: str,
        expected_files: list[str],
        expected_tests: list[str] | None = None,
        simulated_markers: list[str] | None = None,
        evidence_ids: list[str] | None = None,
        repo_path: str | Path | None = None,
    ) -> FeatureTruthAudit:
        target_root = Path(repo_path).resolve() if repo_path else self.repo_path
        expected_tests = expected_tests or []
        markers = simulated_markers or [
            "SIMULATED" + "_ONLY",
            "MOCK" + "_PROVIDER",
            "stub" + "_only",
        ]
        evidence_ids = evidence_ids or []

        existing_files: list[str] = []
        missing_files: list[str] = []
        simulated_hits: list[str] = []
        notes: list[str] = []

        for rel in expected_files:
            full = target_root / rel
            if full.is_file():
                existing_files.append(rel)
                try:
                    text = full.read_text(encoding="utf-8", errors="ignore")
                    for marker in markers:
                        if marker in text:
                            simulated_hits.append(f"{rel}:{marker}")
                except Exception:
                    pass
            else:
                missing_files.append(rel)

        existing_tests: list[str] = []
        missing_tests: list[str] = []
        for rel in expected_tests:
            full = target_root / rel
            if full.is_file():
                existing_tests.append(rel)
            else:
                missing_tests.append(rel)

        # Check recorded evidence for passing execution or production verification
        valid_evidence = [self._evidence[eid] for eid in evidence_ids if eid in self._evidence]
        has_failing_execution = any(
            ev.kind == ClaimActionType.EXECUTED.value
            and ev.exit_code is not None
            and ev.exit_code != 0
            for ev in valid_evidence
        )
        has_prod_verified = any(ev.kind == ClaimActionType.VERIFIED.value for ev in valid_evidence)

        if not expected_files or (not existing_files and missing_files):
            status = FeatureVerificationStatus.NOT_IMPLEMENTED
            notes.append("None of the expected implementation files exist in the repository.")
        elif has_failing_execution:
            status = FeatureVerificationStatus.BROKEN
            notes.append("Recorded execution evidence failed with a non-zero exit code.")
        elif simulated_hits:
            status = FeatureVerificationStatus.SIMULATED
            notes.append(f"Simulation markers detected: {', '.join(simulated_hits)}.")
        elif missing_files or missing_tests:
            status = FeatureVerificationStatus.PARTIAL
            notes.append("Some expected implementation or test files are missing.")
        elif has_prod_verified:
            status = FeatureVerificationStatus.PRODUCTION_VERIFIED
            notes.append("All expected files/tests exist and verified evidence is recorded.")
        else:
            status = FeatureVerificationStatus.IMPLEMENTED
            notes.append("All expected files and tests exist in repository.")

        audit = FeatureTruthAudit(
            feature_id=feature_id,
            name=name,
            status=status,
            existing_files=existing_files,
            missing_files=missing_files,
            existing_tests=existing_tests,
            missing_tests=missing_tests,
            simulated_hits=simulated_hits,
            evidence_ids=[ev.evidence_id for ev in valid_evidence],
            notes=notes,
            audited_at=_utc_now(),
        )
        self._audits[feature_id] = audit
        return audit

    def verify_agent_claim(
        self,
        claim_type: str,
        target: str,
        evidence_ids: list[str] | None = None,
    ) -> ClaimVerificationResult:
        normalized_claim = claim_type.strip().lower()
        normalized_target = target.strip()
        candidate_ids = evidence_ids or list(self._evidence.keys())

        matched: list[str] = []
        for eid in candidate_ids:
            ev = self._evidence.get(eid)
            if not ev:
                continue
            if ev.kind == normalized_claim and ev.target == normalized_target:
                if normalized_claim == ClaimActionType.EXECUTED.value and ev.exit_code not in (
                    None,
                    0,
                ):
                    continue
                matched.append(eid)

        if matched:
            return ClaimVerificationResult(
                claim_type=normalized_claim,
                target=normalized_target,
                allowed=True,
                reason=f"Claim '{normalized_claim}' on '{normalized_target}' is backed by {len(matched)} evidence record(s).",
                matched_evidence_ids=matched,
                checked_at=_utc_now(),
            )

        return ClaimVerificationResult(
            claim_type=normalized_claim,
            target=normalized_target,
            allowed=False,
            reason=(
                f"Rejected unverified claim: no matching '{normalized_claim}' evidence recorded for "
                f"'{normalized_target}'. Never claim to have inspected, executed, deployed, merged, "
                "or verified something without recorded evidence."
            ),
            matched_evidence_ids=[],
            checked_at=_utc_now(),
        )

    def get_truth_report(self, repo_path: str | Path | None = None) -> dict[str, Any]:
        snapshot = self.inspect_repository(repo_path=repo_path)
        return {
            "snapshot": snapshot.to_dict(),
            "audits": [a.to_dict() for a in self._audits.values()],
            "evidence": [e.to_dict() for e in self._evidence.values()],
            "summary": {
                "total_audits": len(self._audits),
                "total_evidence": len(self._evidence),
                "is_dirty": snapshot.is_dirty,
                "branch": snapshot.branch,
                "head_sha": snapshot.head_sha,
            },
        }


_DEFAULT_ENGINE = RepoTruthEngine()


def get_repo_truth_engine() -> RepoTruthEngine:
    return _DEFAULT_ENGINE
